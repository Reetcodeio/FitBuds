import ExpoModulesCore
import HealthKit
import Vision
import Speech
import AVFoundation
import UIKit

public final class FitBudsDeviceModule: Module {
  private let store = HKHealthStore()
  private let speech = SFSpeechRecognizer()
  private var engine: AVAudioEngine?
  private var speechTask: SFSpeechRecognitionTask?
  private var speechRequest: SFSpeechAudioBufferRecognitionRequest?
  private var pending: Promise?
  // The words so far, and the timer that ends a listening session when nothing new is heard.
  private var heard = ""
  private var quietTimer: DispatchWorkItem?
  // One clip being recorded for the server to write down. Only one of speech and clip runs at a time.
  private var clipPromise: Promise?
  private var recorder: AVAudioRecorder?
  private var clipTimer: Timer?
  private var lastVoice = Date()
  private var roomLevel: Float = 0
  private var watchers: [NSObjectProtocol] = []
  // Counts sessions, so an answer to a permission question can't start one that has already ended.
  private var turn = 0

  public func definition() -> ModuleDefinition {
    Name("FitBudsDevice")
    // The words as they are heard, while listen() is running.
    // onRecording: the microphone is really on, after any permission questions.
    Events("onHeard", "onRecording")
    OnCreate {
      // A clip left behind when the app was closed halfway.
      try? FileManager.default.removeItem(at: FitBudsDeviceModule.clipFolder)
      self.watchForInterruptions()
    }
    AsyncFunction("requestHealth") { (promise: Promise) in
      guard HKHealthStore.isHealthDataAvailable(),
            let steps = HKQuantityType.quantityType(forIdentifier: .stepCount),
            let energy = HKQuantityType.quantityType(forIdentifier: .activeEnergyBurned) else {
        promise.reject("UNAVAILABLE", "Health data is unavailable on this device."); return
      }
      self.store.requestAuthorization(toShare: [], read: [steps, energy]) { ok, error in
        if let error = error { promise.reject("HEALTH", error.localizedDescription) }
        else { promise.resolve(ok) }
      }
    }
    AsyncFunction("daily") { (day: String, promise: Promise) in
      let formatter = DateFormatter()
      formatter.locale = Locale(identifier: "en_US_POSIX")
      formatter.calendar = Calendar(identifier: .gregorian)
      formatter.timeZone = .current
      formatter.dateFormat = "yyyy-MM-dd"
      guard let start = formatter.date(from: day), let end = Calendar.current.date(byAdding: .day, value: 1, to: start) else {
        promise.reject("DATE", "Invalid diary date."); return
      }
      let predicate = HKQuery.predicateForSamples(withStart: start, end: end, options: .strictStartDate)
      let fields: [(HKQuantityTypeIdentifier, HKUnit, String)] = [(.stepCount,.count(),"steps"),(.activeEnergyBurned,.kilocalorie(),"active_kcal")]
      let group = DispatchGroup()
      let lock = NSLock()
      var result: [String: Double] = [:]
      var errors: [String] = []
      for (id, unit, key) in fields {
        guard let type = HKQuantityType.quantityType(forIdentifier:id) else { continue }
        group.enter()
        let q = HKStatisticsQuery(quantityType:type,quantitySamplePredicate:predicate,options:.cumulativeSum) { _, stats, error in
          lock.lock()
          if let quantity = stats?.sumQuantity() { result[key] = quantity.doubleValue(for:unit) }
          if let error = error as NSError?, error.code != HKError.Code.errorNoData.rawValue { errors.append(error.localizedDescription) }
          lock.unlock()
          group.leave()
        }
        self.store.execute(q)
      }
      group.notify(queue:.main) {
        if result.isEmpty, let error = errors.first { promise.reject("HEALTH", error) }
        else { promise.resolve(result) }
      }
    }
    AsyncFunction("classifyPhoto") { (uri: String) -> [String] in
      guard let url = URL(string:uri), url.isFileURL else { return [] }
      let classification = VNClassifyImageRequest()
      let ocr = VNRecognizeTextRequest()
      ocr.recognitionLevel = .accurate
      try VNImageRequestHandler(url:url).perform([classification,ocr])
      let labels = (classification.results ?? []).filter { $0.confidence >= 0.18 }.prefix(9)
        .map { $0.identifier.components(separatedBy:",")[0].replacingOccurrences(of:"_",with:" ") }
      let words = (ocr.results ?? []).prefix(4).compactMap { $0.topCandidates(1).first?.string }
      return Array((labels + words).prefix(12))
    }
    // One short dictation that ends by itself after 9 seconds. Kept for older app code.
    AsyncFunction("dictate") { (promise: Promise) in
      self.beginSpeech(promise, quiet: nil)
    }
    // Listening that the person can stop. It ends on stopListening(), after `quiet` seconds with
    // nothing new heard, or after a minute, and answers with everything heard until then.
    AsyncFunction("listen") { (quiet: Double, promise: Promise) in
      self.beginSpeech(promise, quiet: min(max(quiet, 2), 60))
    }
    AsyncFunction("stopListening") { (promise: Promise) in
      DispatchQueue.main.async {
        self.finishSpeech(self.heard, "Nothing was heard.")
        promise.resolve(nil)
      }
    }
    // Records one clip: 16 kHz, 16-bit, one channel, so the server can measure it exactly. It ends on
    // stopClip(), after `quiet` seconds of silence or after `longest` seconds, and answers with the
    // file. cancelClip(), a call, another app or the background end it with an error and no file.
    AsyncFunction("recordClip") { (quiet: Double, longest: Double, promise: Promise) in
      self.beginClip(promise, quiet: min(max(quiet, 2), 60), longest: min(max(longest, 2), 60))
    }
    AsyncFunction("stopClip") { (promise: Promise) in
      DispatchQueue.main.async { self.endClip(nil); promise.resolve(nil) }
    }
    AsyncFunction("cancelClip") { (promise: Promise) in
      DispatchQueue.main.async { self.endClip("Recording cancelled."); promise.resolve(nil) }
    }
    // Deletes every clip on this phone.
    AsyncFunction("deleteClips") { (promise: Promise) in
      DispatchQueue.main.async {
        if self.clipPromise == nil { try? FileManager.default.removeItem(at: FitBudsDeviceModule.clipFolder) }
        promise.resolve(nil)
      }
    }
    OnDestroy {
      self.watchers.forEach { NotificationCenter.default.removeObserver($0) }
      self.watchers = []
      DispatchQueue.main.async {
        self.finishSpeech(nil,"Dictation ended.")
        self.endClip("Recording ended.")
      }
    }
  }

  private func beginSpeech(_ promise: Promise, quiet: Double?) {
    DispatchQueue.main.async {
      if self.pending != nil || self.clipPromise != nil { promise.reject("BUSY","Finish the previous dictation."); return }
      self.pending = promise
      self.turn += 1
      let mine = self.turn
      SFSpeechRecognizer.requestAuthorization { permission in
        guard permission == .authorized else {
          DispatchQueue.main.async { self.finishSpeech(nil, "Speech permission is required.") }; return
        }
        AVAudioSession.sharedInstance().requestRecordPermission { granted in
          DispatchQueue.main.async {
            // Stopped while the question was on screen: the microphone must not come on now.
            guard self.pending != nil, self.turn == mine else { return }
            if granted { self.startSpeech(quiet: quiet) } else { self.finishSpeech(nil,"Microphone permission is required.") }
          }
        }
      }
    }
  }

  // ---------- one clip ----------

  private static let clipFolder = FileManager.default.temporaryDirectory.appendingPathComponent("voice-clips", isDirectory: true)

  // A call, Siri, another app taking the microphone, or leaving the app ends any session at once.
  private func watchForInterruptions() {
    let center = NotificationCenter.default
    let stop: (String) -> Void = { [weak self] why in
      self?.finishSpeech(nil, why)
      self?.endClip(why)
    }
    watchers = [
      center.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { _ in
        stop("Listening stopped because you left the app. Nothing was sent.")
      },
      center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { note in
        let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
        if raw == AVAudioSession.InterruptionType.began.rawValue {
          stop("Listening was interrupted. Nothing was sent.")
        }
      },
      center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) { _ in
        stop("The microphone stopped. Nothing was sent.")
      },
    ]
  }

  private func beginClip(_ promise: Promise, quiet: Double, longest: Double) {
    DispatchQueue.main.async {
      if self.pending != nil || self.clipPromise != nil { promise.reject("BUSY","Finish the previous recording."); return }
      self.clipPromise = promise
      self.turn += 1
      let mine = self.turn
      AVAudioSession.sharedInstance().requestRecordPermission { granted in
        DispatchQueue.main.async {
          // Cancelled while the question was on screen: the microphone must not come on now.
          guard self.clipPromise != nil, self.turn == mine else { return }
          if granted { self.startClip(quiet: quiet, longest: longest) }
          else { self.endClip("Microphone permission is required. Turn it on in Settings, or type the foods.") }
        }
      }
    }
  }

  private func startClip(quiet: Double, longest: Double) {
    guard UIApplication.shared.applicationState != .background else { endClip("Recording needs the app to be open."); return }
    do {
      let folder = FitBudsDeviceModule.clipFolder
      try? FileManager.default.removeItem(at: folder)
      try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
      let session = AVAudioSession.sharedInstance()
      try session.setCategory(.record, mode: .measurement, options: .duckOthers)
      try session.setActive(true)
      let settings: [String: Any] = [
        AVFormatIDKey: Int(kAudioFormatLinearPCM), AVSampleRateKey: 16000.0, AVNumberOfChannelsKey: 1,
        AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false,
      ]
      let clip = try AVAudioRecorder(url: folder.appendingPathComponent(UUID().uuidString + ".wav"), settings: settings)
      clip.isMeteringEnabled = true
      recorder = clip
      guard clip.record() else { endClip("No microphone input."); return }
      sendEvent("onRecording", [:])
      // The room's own level is learned as it goes: speech is clearly louder than the quietest moment.
      let began = Date()
      lastVoice = began
      roomLevel = 0
      let timer = Timer(timeInterval: 0.1, repeats: true) { [weak self, weak clip] timer in
        guard let self = self, let clip = clip, self.recorder === clip else { timer.invalidate(); return }
        clip.updateMeters()
        let level = clip.averagePower(forChannel: 0)
        let now = Date()
        // The first readings come before the microphone has settled.
        if now.timeIntervalSince(began) > 0.5, level > -100 { self.roomLevel = min(self.roomLevel, level) }
        if level > max(self.roomLevel + 10, -50) { self.lastVoice = now }
        if !clip.isRecording { self.endClip("The microphone stopped. Nothing was sent.") }
        else if now.timeIntervalSince(self.lastVoice) >= quiet || now.timeIntervalSince(began) >= longest { self.endClip(nil) }
      }
      RunLoop.main.add(timer, forMode: .common)
      clipTimer = timer
    } catch { endClip(error.localizedDescription) }
  }

  // Switches the microphone off first, whatever the reason. why: nil when the clip is to be used.
  private func endClip(_ why: String?) {
    guard let promise = clipPromise else { return }
    clipPromise = nil
    clipTimer?.invalidate()
    clipTimer = nil
    let clip = recorder
    recorder = nil
    clip?.stop()
    try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    if let clip = clip, why == nil { promise.resolve(["uri": clip.url.absoluteString]); return }
    clip?.deleteRecording()
    promise.reject("CLIP", why ?? "Nothing was recorded.")
  }

  // Ends the session if nothing new is heard for `quiet` seconds from now.
  private func restartQuietTimer(_ quiet: Double, _ req: SFSpeechAudioBufferRecognitionRequest) {
    quietTimer?.cancel()
    let work = DispatchWorkItem { [weak self, weak req] in
      guard let self = self, let req = req, self.speechRequest === req else { return }
      self.finishSpeech(self.heard, "No speech detected.")
    }
    quietTimer = work
    DispatchQueue.main.asyncAfter(deadline: .now() + quiet, execute: work)
  }

  private func startSpeech(quiet: Double?) {
    guard let recognizer = speech, recognizer.isAvailable else { finishSpeech(nil,"Speech recognition is unavailable."); return }
    do {
      let session = AVAudioSession.sharedInstance()
      try session.setCategory(.record,mode:.measurement,options:.duckOthers)
      try session.setActive(true)
      let input = AVAudioEngine()
      let req = SFSpeechAudioBufferRecognitionRequest()
      req.shouldReportPartialResults = true
      engine = input
      speechRequest = req
      let node = input.inputNode
      let format = node.outputFormat(forBus:0)
      guard format.sampleRate > 0 && format.channelCount > 0 else { finishSpeech(nil,"No microphone input."); return }
      node.installTap(onBus:0,bufferSize:1024,format:format) { buffer,_ in req.append(buffer) }
      input.prepare()
      try input.start()
      heard = ""
      speechTask = recognizer.recognitionTask(with:req) { result,error in
        DispatchQueue.main.async {
          guard self.speechRequest === req else { return }
          if let result = result {
            let text = result.bestTranscription.formattedString
            if let quiet = quiet, text != self.heard {
              self.sendEvent("onHeard", ["text": text])
              self.restartQuietTimer(quiet, req)
            }
            self.heard = text
          }
          if result?.isFinal == true || error != nil { self.finishSpeech(self.heard,error?.localizedDescription) }
        }
      }
      if let quiet = quiet { restartQuietTimer(quiet, req) }
      // The longest any session runs: 9 seconds for dictate(), a minute for listen().
      let longest: Double = quiet == nil ? 9 : 60
      DispatchQueue.main.asyncAfter(deadline:.now() + longest) { [weak self, weak req] in
        guard let self = self, let req = req, self.speechRequest === req else { return }
        self.finishSpeech(self.heard, "No speech detected.")
      }
    } catch { finishSpeech(nil,error.localizedDescription) }
  }

  private func finishSpeech(_ text: String?, _ reason: String?) {
    guard let p = pending else { return }
    pending = nil
    quietTimer?.cancel()
    quietTimer = nil
    if let e = engine, e.isRunning { e.stop(); e.inputNode.removeTap(onBus:0) }
    speechRequest?.endAudio()
    speechTask?.cancel()
    engine = nil; speechTask = nil; speechRequest = nil
    try? AVAudioSession.sharedInstance().setActive(false,options:.notifyOthersOnDeactivation)
    if let text = text, !text.isEmpty { p.resolve(text) }
    else { p.reject("SPEECH", reason ?? "No speech detected.") }
  }
}
