from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path("project")
JAVA = ROOT / "app/src/main/java/com/k2fsa/sherpa/onnx/tts/engine"
ENGINE = JAVA / "TtsEngine.kt"
MANIFEST = ROOT / "app/src/main/AndroidManifest.xml"
SETUP = JAVA / "ModelSetupActivity.kt"

def fail(message):
    print("ERROR:", message)
    sys.exit(1)

# 检查官方源码
for path in (ENGINE, MANIFEST):
    if not path.is_file():
        fail(f"找不到必要文件：{path}")

source = ENGINE.read_text(encoding="utf-8")
# 确保导入 Android Context
if "import android.content.Context" not in source:
    source = source.replace(
        "package com.k2fsa.sherpa.onnx.tts.engine",
        "package com.k2fsa.sherpa.onnx.tts.engine\n\nimport android.content.Context",
        1
    )
# 1. 在 getOfflineTtsConfig 之前设置模型参数。
# 这样不会被前面的默认 null 赋值覆盖。
anchor = "val config = getOfflineTtsConfig("
if anchor not in source:
    fail("找不到 getOfflineTtsConfig，请检查官方 TtsEngine.kt。")

config_code = '''
        // Sherpa 中文离线模型：从应用私有目录加载
        modelDir = context.getSharedPreferences(
            "sherpa_model", Context.MODE_PRIVATE
        ).getString("model_dir", null)

        require(!modelDir.isNullOrBlank()) {
            "尚未导入中文模型，请先打开应用选择模型文件夹"
        }

        require(
            java.io.File(modelDir!!, "model.onnx").isFile &&
            java.io.File(modelDir!!, "tokens.txt").isFile &&
            java.io.File(modelDir!!, "lexicon.txt").isFile &&
            java.io.File(modelDir!!, "rule.far").isFile
        ) {
            "中文模型文件不完整，请重新导入"
        }

        modelName = "model.onnx"
        acousticModelName = null
        vocoder = null
        voices = null
        ruleFsts = null
        ruleFars = "$modelDir/rule.far"
        lexicon = "lexicon.txt"
        lang = "zho"
        lang2 = null

'''

if "sherpa_model" not in source:
    source = source.replace(anchor, config_code + anchor, 1)

# 2. 使用文件系统加载，而不是 APK assets
pattern = (
    r'tts\s*=\s*OfflineTts\s*\(\s*'
    r'assetManager\s*=\s*assets\s*,\s*'
    r'config\s*=\s*config\s*\)'
)

source, count = re.subn(
    pattern,
    "tts = OfflineTts(config = config)",
    source,
    count=1
)

if count == 0 and "OfflineTts(config = config)" not in source:
    fail("找不到 OfflineTts 初始化语句，停止修改。")

ENGINE.write_text(source, encoding="utf-8")
print("已修改 TtsEngine.kt")

# 3. 创建模型文件夹导入界面
setup_code = r'''package com.k2fsa.sherpa.onnx.tts.engine

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.DocumentsContract
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import java.io.File

class ModelSetupActivity : Activity() {

    companion object {
        private const val REQUEST_FOLDER = 721
        private const val MODEL_NAME = "vits-icefall-zh-aishell3"
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val saved = getSharedPreferences(
            "sherpa_model", MODE_PRIVATE
        ).getString("model_dir", null)

        if (isModelReady(saved)) {
            openMain()
            return
        }

        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(32, 48, 32, 48)
        }

        val title = TextView(this).apply {
            text = "Sherpa 中文离线语音"
            textSize = 23f
            gravity = Gravity.CENTER
        }

        val info = TextView(this).apply {
            text = "首次使用需要导入中文模型。\n\n" +
                "请先解压 vits-icefall-zh-aishell3.tar.bz2，" +
                "然后选择解压得到的模型文件夹。\n\n" +
                "文件夹内应有 model.onnx、tokens.txt、" +
                "lexicon.txt 和 rule.far。"
            textSize = 16f
        }

        val button = Button(this).apply {
            text = "选择中文模型文件夹"
            setOnClickListener {
                val intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
                startActivityForResult(intent, REQUEST_FOLDER)
            }
        }

        layout.addView(title)
        layout.addView(info)
        layout.addView(button)
        setContentView(layout)
    }

    @Deprecated("Deprecated in Android")
    override fun onActivityResult(
        requestCode: Int,
        resultCode: Int,
        data: Intent?
    ) {
        super.onActivityResult(requestCode, resultCode, data)

        if (requestCode != REQUEST_FOLDER || resultCode != RESULT_OK) {
            return
        }

        val treeUri = data?.data
        if (treeUri == null) {
            showError("没有取得文件夹")
            return
        }

        try {
            val destination = File(filesDir, "models/$MODEL_NAME")

            if (destination.exists()) {
                destination.deleteRecursively()
            }
            destination.mkdirs()

            val rootId = DocumentsContract.getTreeDocumentId(treeUri)
            copyChildren(treeUri, rootId, destination)

            if (!isModelReady(destination.absolutePath)) {
                destination.deleteRecursively()
                showError(
                    "模型文件不完整。请确认选择的是包含 model.onnx、" +
                    "tokens.txt、lexicon.txt 和 rule.far 的文件夹。"
                )
                return
            }

            getSharedPreferences(
                "sherpa_model", MODE_PRIVATE
            ).edit().putString(
                "model_dir", destination.absolutePath
            ).apply()

            Toast.makeText(
                this, "中文模型导入成功", Toast.LENGTH_LONG
            ).show()

            openMain()

        } catch (e: Exception) {
            showError("导入失败：" + (e.message ?: "未知错误"))
        }
    }

    private fun copyChildren(
        treeUri: Uri,
        parentId: String,
        destination: File
    ) {
        val childrenUri =
            DocumentsContract.buildChildDocumentsUriUsingTree(
                treeUri, parentId
            )

        val columns = arrayOf(
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_MIME_TYPE
        )

        contentResolver.query(
            childrenUri, columns, null, null, null
        )?.use { cursor ->

            val idIndex = cursor.getColumnIndexOrThrow(
                DocumentsContract.Document.COLUMN_DOCUMENT_ID
            )
            val nameIndex = cursor.getColumnIndexOrThrow(
                DocumentsContract.Document.COLUMN_DISPLAY_NAME
            )
            val typeIndex = cursor.getColumnIndexOrThrow(
                DocumentsContract.Document.COLUMN_MIME_TYPE
            )

            while (cursor.moveToNext()) {
                val id = cursor.getString(idIndex)
                val name = cursor.getString(nameIndex)
                val mime = cursor.getString(typeIndex)

                if (name.isNullOrBlank() || File(name).name != name) {
                    continue
                }

                val childFile = File(destination, name)

                if (mime == DocumentsContract.Document.MIME_TYPE_DIR) {
                    childFile.mkdirs()
                    copyChildren(treeUri, id, childFile)
                } else {
                    val childUri =
                        DocumentsContract.buildDocumentUriUsingTree(
                            treeUri, id
                        )

                    contentResolver.openInputStream(childUri)?.use { input ->
                        childFile.outputStream().use { output ->
                            input.copyTo(output)
                        }
                    }
                }
            }
        }
    }

    private fun isModelReady(path: String?): Boolean {
        if (path.isNullOrBlank()) return false

        val dir = File(path)
        return File(dir, "model.onnx").isFile &&
            File(dir, "tokens.txt").isFile &&
            File(dir, "lexicon.txt").isFile &&
            File(dir, "rule.far").isFile
    }

    private fun showError(message: String) {
        AlertDialog.Builder(this)
            .setTitle("模型导入")
            .setMessage(message)
            .setPositiveButton("确定", null)
            .show()
    }

    private fun openMain() {
        startActivity(Intent(this, MainActivity::class.java))
        finish()
    }
}
'''

SETUP.write_text(setup_code, encoding="utf-8")
print("已创建 ModelSetupActivity.kt")

# 4. 修改 Manifest：首次启动进入模型导入界面
ET.register_namespace(
    "android", "http://schemas.android.com/apk/res/android"
)

ANDROID = "{http://schemas.android.com/apk/res/android}"

tree = ET.parse(MANIFEST)
root = tree.getroot()
application = root.find("application")

if application is None:
    fail("Manifest 中找不到 application。")

main_activity = None

for activity in application.findall("activity"):
    name = activity.get(ANDROID + "name", "")
    if name.endswith(".MainActivity") or name == "MainActivity":
        main_activity = activity
        break

if main_activity is None:
    fail("Manifest 中找不到 MainActivity。")

# 移除 MainActivity 原来的桌面启动入口
for intent_filter in list(main_activity.findall("intent-filter")):
    actions = [
        item.get(ANDROID + "name")
        for item in intent_filter.findall("action")
    ]
    categories = [
        item.get(ANDROID + "name")
        for item in intent_filter.findall("category")
    ]

    if (
        "android.intent.action.MAIN" in actions
        and "android.intent.category.LAUNCHER" in categories
    ):
        main_activity.remove(intent_filter)

main_activity.set(ANDROID + "exported", "false")

# 避免重复添加导入 Activity
for activity in list(application.findall("activity")):
    if activity.get(ANDROID + "name") == (
        "com.k2fsa.sherpa.onnx.tts.engine.ModelSetupActivity"
    ):
        application.remove(activity)

setup_activity = ET.SubElement(
    application, "activity", {
        ANDROID + "name":
            "com.k2fsa.sherpa.onnx.tts.engine.ModelSetupActivity",
        ANDROID + "label": "Sherpa 中文离线语音",
        ANDROID + "exported": "true"
    }
)

intent_filter = ET.SubElement(setup_activity, "intent-filter")
ET.SubElement(intent_filter, "action", {
    ANDROID + "name": "android.intent.action.MAIN"
})
ET.SubElement(intent_filter, "category", {
    ANDROID + "name": "android.intent.category.LAUNCHER"
})

tree.write(MANIFEST, encoding="utf-8", xml_declaration=True)

# --------------------------------------------------
# 5. 修复系统 TTS 服务的空值和模型未导入问题
# --------------------------------------------------

SERVICE = JAVA / "TtsService.kt"

if not SERVICE.is_file():
    fail(f"找不到 TtsService.kt：{SERVICE}")

service = SERVICE.read_text(encoding="utf-8")

# 5.1 修改服务启动：只有模型存在时才初始化
pattern = (
    r'override fun onCreate\(\)\s*\{.*?'
    r'(?=\n\s*override fun onDestroy\(\))'
)

replacement = '''override fun onCreate() {
        Log.i(TAG, "onCreate tts service")
        super.onCreate()

        val modelDir = application.getSharedPreferences(
            "sherpa_model", MODE_PRIVATE
        ).getString("model_dir", null)

        if (!modelDir.isNullOrBlank() &&
            java.io.File(modelDir, "model.onnx").isFile &&
            java.io.File(modelDir, "tokens.txt").isFile
        ) {
            runCatching {
                TtsEngine.createTts(application)
            }.onFailure {
                Log.e(TAG, "中文模型初始化失败", it)
            }
        }
    }

    '''

service, count = re.subn(
    pattern, replacement, service, count=1, flags=re.S
)

if count != 1:
    fail("无法安全修改 TtsService.onCreate()")

# 5.2 允许已导入模型的中文请求，并防止空值
old_supports = re.compile(
    r'private fun supports\(lang: String\): Boolean\s*=\s*'
    r'lang == TtsEngine\.lang \|\| lang == TtsEngine\.lang2 \|\| isPali\(\)'
)

new_supports = '''private fun supports(lang: String): Boolean {
        val modelDir = getSharedPreferences(
            "sherpa_model", MODE_PRIVATE
        ).getString("model_dir", null)

        val modelReady = !modelDir.isNullOrBlank() &&
            java.io.File(modelDir, "model.onnx").isFile &&
            java.io.File(modelDir, "tokens.txt").isFile &&
            java.io.File(modelDir, "lexicon.txt").isFile &&
            java.io.File(modelDir, "rule.far").isFile

        return (lang == "zho" && modelReady) ||
            lang == TtsEngine.lang ||
            lang == TtsEngine.lang2 ||
            isPali()
    }'''

service, count = old_supports.subn(
    new_supports, service, count=1
)

if count != 1:
    fail("无法安全修改 TtsService.supports()")
# 5.2.1 防止模型初始化失败导致 TTS 服务崩溃
old_load = '''TtsEngine.createTts(application)
            TextToSpeech.LANG_AVAILABLE'''

new_load = '''try {
                TtsEngine.createTts(application)
                TextToSpeech.LANG_AVAILABLE
            } catch (e: Exception) {
                Log.e(TAG, "中文 TTS 初始化失败", e)
                TextToSpeech.LANG_NOT_SUPPORTED
            }'''

if old_load not in service:
    fail("找不到 onLoadLanguage() 初始化代码")

service = service.replace(old_load, new_load, 1)
# 5.3 防止系统查询语言时出现空指针
old_language = 'return arrayOf(TtsEngine.lang!!, "", "")'
new_language = 'return arrayOf(TtsEngine.lang ?: "", "", "")'

if old_language not in service:
    fail("找不到 onGetLanguage() 的原始代码")

service = service.replace(old_language, new_language, 1)

# 5.4 防止尚未初始化 TTS 时合成语音发生空指针
old_tts = 'val tts = TtsEngine.tts!!'
new_tts = '''val tts = TtsEngine.tts
       if (tts == null) {
           Log.e(TAG, "TTS 尚未初始化，无法合成语音")
           callback.error()
           return
       }'''

if old_tts not in service:
    fail("找不到 TtsEngine.tts!! 初始化语句")

service = service.replace(old_tts, new_tts, 1)

SERVICE.write_text(service, encoding="utf-8")
print("已修复 TtsService.kt")

# --------------------------------------------------
# 6. 修复 CheckVoiceData：检查中文模型是否真正存在
# --------------------------------------------------

CHECK = JAVA / "CheckVoiceData.kt"

if not CHECK.is_file():
    fail(f"找不到 CheckVoiceData.kt：{CHECK}")

check_code = '''package com.k2fsa.sherpa.onnx.tts.engine

import android.content.Intent
import android.os.Bundle
import android.speech.tts.TextToSpeech
import androidx.appcompat.app.AppCompatActivity
import java.io.File

class CheckVoiceData : AppCompatActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val modelDir = getSharedPreferences(
            "sherpa_model", MODE_PRIVATE
        ).getString("model_dir", null)

        val ready = !modelDir.isNullOrBlank() &&
            File(modelDir, "model.onnx").isFile &&
            File(modelDir, "tokens.txt").isFile &&
            File(modelDir, "lexicon.txt").isFile &&
            File(modelDir, "rule.far").isFile

        val resultIntent = Intent()

        if (ready) {
            resultIntent.putStringArrayListExtra(
                TextToSpeech.Engine.EXTRA_AVAILABLE_VOICES,
                arrayListOf("zho")
            )
            resultIntent.putStringArrayListExtra(
                TextToSpeech.Engine.EXTRA_UNAVAILABLE_VOICES,
                arrayListOf()
            )

            setResult(
                TextToSpeech.Engine.CHECK_VOICE_DATA_PASS,
                resultIntent
            )
        } else {
            resultIntent.putStringArrayListExtra(
                TextToSpeech.Engine.EXTRA_AVAILABLE_VOICES,
                arrayListOf()
            )
            resultIntent.putStringArrayListExtra(
                TextToSpeech.Engine.EXTRA_UNAVAILABLE_VOICES,
                arrayListOf("zho")
            )

            setResult(
                TextToSpeech.Engine.CHECK_VOICE_DATA_FAIL,
                resultIntent
            )
        }

        finish()
    }
}
'''

CHECK.write_text(check_code, encoding="utf-8")
print("已修复 CheckVoiceData.kt")

print("已修改 AndroidManifest.xml")
print("模型导入和系统 TTS 服务补丁完成")
