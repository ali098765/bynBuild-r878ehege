package com.nabd.repurpose

import android.content.Intent
import androidx.activity.ComponentActivity
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.asRequestBody
import okio.BufferedSink
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) { super.onCreate(savedInstanceState); setContent { AppScreen() } }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun AppScreen() {
    val context = LocalContext.current
    val activity = context as ComponentActivity
    var server by remember { mutableStateOf("https://YOUR-SERVICE.onrender.com") }
    var selected by remember { mutableStateOf<Uri?>(null) }
    var fileName by remember { mutableStateOf("لم يتم اختيار فيديو") }
    var status by remember { mutableStateOf("أدخل رابط الخادم السحابي أولاً") }
    var busy by remember { mutableStateOf(false) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) { selected = uri; fileName = uri.lastPathSegment ?: "تم اختيار فيديو"; runCatching { context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION) } }
    }
    MaterialTheme(colorScheme = darkColorScheme()) {
        Scaffold { pad ->
            Column(Modifier.fillMaxSize().padding(pad).padding(20.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                Text("إعادة تجهيز الريلز", style = MaterialTheme.typography.headlineMedium, textAlign = TextAlign.Center, modifier = Modifier.fillMaxWidth())
                Text("اختر فيديو تملكه أو لديك إذن باستخدامه، وسيتم إنشاء نسخة تحرير جديدة مع كابشن عربي.", textAlign = TextAlign.Center)
                OutlinedTextField(value = server, onValueChange = { server = it.trim() }, label = { Text("رابط الخادم السحابي") }, modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedButton(onClick = { picker.launch(arrayOf("video/*")) }, modifier = Modifier.fillMaxWidth()) { Text("اختيار فيديو من الهاتف") }
                Text(fileName, modifier = Modifier.fillMaxWidth(), textAlign = TextAlign.Center)
                Button(onClick = {
                    val uri = selected
                    if (uri == null) { status = "اختر فيديو أولاً"; return@Button }
                    if (!server.startsWith("https://") || server.contains("YOUR-SERVICE")) { status = "ضع رابط الخادم المنشور على Render"; return@Button }
                    busy = true; status = "جارٍ رفع الفيديو ومعالجته…"
                    Thread {
                        try {
                            val input = context.contentResolver.openInputStream(uri) ?: error("تعذر فتح الفيديو")
                            val temp = File(context.cacheDir, "upload_${System.currentTimeMillis()}.mp4")
                            input.use { src -> temp.outputStream().use { dst -> src.copyTo(dst) } }
                            val client = OkHttpClient.Builder().callTimeout(60, TimeUnit.MINUTES).build()
                            val body = MultipartBody.Builder().setType(MultipartBody.FORM)
                                .addFormDataPart("file", "video.mp4", temp.asRequestBody("video/mp4".toMediaType())).build()
                            val request = Request.Builder().url(server.trimEnd('/') + "/process").post(body).build()
                            client.newCall(request).execute().use { response ->
                                if (!response.isSuccessful) error("الخادم أعاد ${response.code}: ${response.body?.string()?.take(500)}")
                                val out = File(context.getExternalFilesDir(null), "arabic_repurpose_${System.currentTimeMillis()}.mp4")
                                response.body?.byteStream()?.use { src -> out.outputStream().use { dst -> src.copyTo(dst) } } ?: error("الملف الناتج فارغ")
                                activity.runOnUiThread { status = "اكتملت المعالجة. تم الحفظ في: ${out.absolutePath}" }
                            }
                            temp.delete()
                        } catch (e: Exception) { activity.runOnUiThread { status = "فشلت المعالجة: ${e.message}" } }
                        finally { activity.runOnUiThread { busy = false } }
                    }.start()
                }, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text(if (busy) "جارٍ العمل…" else "بدء المعالجة") }
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                Text(status, color = MaterialTheme.colorScheme.secondary)
                Text("يتطلب خادماً سحابياً ومفاتيح Groq وGemini. لا تضع المفاتيح داخل التطبيق.", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}
