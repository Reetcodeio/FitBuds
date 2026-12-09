package dev.fitbuds.device

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.speech.RecognizerIntent
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.ActiveCaloriesBurnedRecord
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.time.TimeRangeFilter
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.label.ImageLabeling
import com.google.mlkit.vision.label.defaults.ImageLabelerOptions
import expo.modules.kotlin.Promise
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import kotlinx.coroutines.*
import java.time.LocalDate
import java.time.ZoneId

private val stepPermission = HealthPermission.getReadPermission(StepsRecord::class)
private val energyPermission = HealthPermission.getReadPermission(ActiveCaloriesBurnedRecord::class)

class HealthPrivacyActivity : Activity() {
  override fun onCreate(state: Bundle?) {
    super.onCreate(state)
    setContentView(TextView(this).apply {
      setPadding(48,64,48,48)
      text = "FitBuds reads steps and active energy for the day you choose. Sync saves these totals to your FitBuds diary. Remove imported data in Connections. Revoke permission in Health Connect."
    })
  }
}

class ConsentActivity : ComponentActivity() {
  companion object { var callback: ((Any?) -> Unit)? = null }
  private fun done(value: Any?) { val f = callback; callback = null; f?.invoke(value); finish() }
  private val health = registerForActivityResult(PermissionController.createRequestPermissionResultContract()) { done(it.isNotEmpty()) }
  private val voice = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
    done(it.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull())
  }
  override fun onCreate(state: Bundle?) {
    super.onCreate(state)
    if (callback == null) { finish(); return }
    if (state != null) return
    try {
      if (intent.getStringExtra("action") == "speech") {
        voice.launch(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM))
      } else { health.launch(setOf(stepPermission, energyPermission)) }
    } catch (_: Exception) { done(null) }
  }
}

class FitBudsDeviceModule : Module() {
  private val scope = CoroutineScope(Dispatchers.IO + SupervisorJob())
  private fun launch(action: String, promise: Promise) {
    val a = appContext.currentActivity
    if (a == null) { promise.reject("NO_ACTIVITY","Open FitBuds on your phone.",null); return }
    a.runOnUiThread {
      if (ConsentActivity.callback != null) { promise.reject("BUSY","Another permission dialog is open.",null); return@runOnUiThread }
      try {
        if (action == "health" && (Build.VERSION.SDK_INT < 28 || HealthConnectClient.getSdkStatus(a) != HealthConnectClient.SDK_AVAILABLE)) {
          promise.reject("UNAVAILABLE","Install or update Health Connect.",null); return@runOnUiThread
        }
        ConsentActivity.callback = { value -> if(value == null) promise.reject("CANCELLED","No result was returned.",null) else promise.resolve(value) }
        a.startActivity(Intent(a,ConsentActivity::class.java).putExtra("action",action))
      } catch(e: Exception) { ConsentActivity.callback=null; promise.reject("DEVICE",e.message,e) }
    }
  }
  override fun definition() = ModuleDefinition {
    Name("FitBudsDevice")
    AsyncFunction("requestHealth") { promise: Promise -> launch("health",promise) }
    AsyncFunction("dictate") { promise: Promise -> launch("speech",promise) }
    AsyncFunction("daily") { day: String, promise: Promise ->
      scope.launch {
        try {
          val context = requireNotNull(appContext.reactContext)
          require(Build.VERSION.SDK_INT >= 28 && HealthConnectClient.getSdkStatus(context)==HealthConnectClient.SDK_AVAILABLE) { "Health Connect is unavailable." }
          val client = HealthConnectClient.getOrCreate(context)
          val granted = client.permissionController.getGrantedPermissions()
          val metrics = buildSet<androidx.health.connect.client.aggregate.AggregateMetric<*>> {
            if(stepPermission in granted) add(StepsRecord.COUNT_TOTAL)
            if(energyPermission in granted) add(ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL)
          }
          require(metrics.isNotEmpty()) { "Allow steps or active energy in Health Connect." }
          val date = LocalDate.parse(day)
          val zone = ZoneId.systemDefault()
          val res=client.aggregate(AggregateRequest(metrics,TimeRangeFilter.between(date.atStartOfDay(zone).toInstant(), date.plusDays(1).atStartOfDay(zone).toInstant())))
          val out=mutableMapOf<String,Double>()
          if (stepPermission in granted) res[StepsRecord.COUNT_TOTAL]?.let { out["steps"]=it.toDouble() }
          if (energyPermission in granted) res[ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL]?.let { out["active_kcal"]=it.inKilocalories }
          promise.resolve(out)
        } catch(e:Exception) { promise.reject("HEALTH",e.message,e) }
      }
    }
    AsyncFunction("classifyPhoto") { input:String, promise:Promise ->
      try {
        val image=InputImage.fromFilePath(requireNotNull(appContext.reactContext),Uri.parse(input))
        val labeler=ImageLabeling.getClient(ImageLabelerOptions.DEFAULT_OPTIONS)
        labeler.process(image).addOnSuccessListener { labels -> promise.resolve(labels.filter { it.confidence >= 0.35 }.take(10).map { it.text }) }
          .addOnFailureListener { e -> promise.reject("VISION",e.message,e) }.addOnCompleteListener { labeler.close() }
      } catch(e:Exception) { promise.reject("VISION",e.message,e) }
    }
    OnDestroy { scope.cancel(); ConsentActivity.callback=null }
  }
}
