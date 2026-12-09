import ExpoModulesCore
import HealthKit
import Vision
import Speech
import AVFoundation

public final class FitBudsDeviceModule: Module {
  private let store = HKHealthStore()
  private let speech = SFSpeechRecognizer()
  private var engine: AVAudioEngine?
  private var speechTask: SFSpeechRecognitionTask?
  private var speechRequest: SFSpeechAudioBufferRecognitionRequest?
  private var pending: Promise?

  public func definition() -> ModuleDefinition {
    Name("FitBudsDevice")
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
    AsyncFunction("dictate") { (promise: Promise) in
      DispatchQueue.main.async {
        if self.pending != nil { promise.reject("BUSY","Finish the previous dictation."); return }
        self.pending = promise
        SFSpeechRecognizer.requestAuthorization { permission in
          guard permission == .authorized else {
            DispatchQueue.main.async { self.finishSpeech(nil, "Speech permission is required.") }; return
          }
          AVAudioSession.sharedInstance().requestRecordPermission { granted in
            DispatchQueue.main.async {
              if granted { self.startSpeech() } else { self.finishSpeech(nil,"Microphone permission is required.") }
            }
          }
        }
      }
    }
    OnDestroy { DispatchQueue.main.async { self.finishSpeech(nil,"Dictation ended.") } }
  }

  private func startSpeech() {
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
      var last = ""
      speechTask = recognizer.recognitionTask(with:req) { result,error in
        DispatchQueue.main.async {
          guard self.speechRequest === req else { return }
          if let result = result { last = result.bestTranscription.formattedString }
          if result?.isFinal == true || error != nil { self.finishSpeech(last,error?.localizedDescription) }
        }
      }
      DispatchQueue.main.asyncAfter(deadline:.now() + 9) { [weak self, weak req] in
        guard let self = self, let req = req, self.speechRequest === req else { return }
        self.finishSpeech(last, "No speech detected.")
      }
    } catch { finishSpeech(nil,error.localizedDescription) }
  }

  private func finishSpeech(_ text: String?, _ reason: String?) {
    guard let p = pending else { return }
    pending = nil
    if let e = engine, e.isRunning { e.stop(); e.inputNode.removeTap(onBus:0) }
    speechRequest?.endAudio()
    speechTask?.cancel()
    engine = nil; speechTask = nil; speechRequest = nil
    try? AVAudioSession.sharedInstance().setActive(false,options:.notifyOthersOnDeactivation)
    if let text = text, !text.isEmpty { p.resolve(text) }
    else { p.reject("SPEECH", reason ?? "No speech detected.") }
  }
}
