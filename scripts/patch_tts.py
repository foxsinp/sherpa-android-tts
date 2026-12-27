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

print("已修改 AndroidManifest.xml")
print("模型导入补丁完成")
