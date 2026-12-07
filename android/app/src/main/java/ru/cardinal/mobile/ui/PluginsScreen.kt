package ru.cardinal.mobile.ui

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONArray
import ru.cardinal.mobile.net.CardinalApi

private data class PluginItem(
    val uuid: String,
    val name: String,
    val version: String,
    val description: String,
    val credits: String,
    val enabled: Boolean,
    val pinned: Boolean,
)

private fun parsePlugins(arr: JSONArray): List<PluginItem> = buildList {
    for (i in 0 until arr.length()) {
        val o = arr.optJSONObject(i) ?: continue
        add(
            PluginItem(
                uuid = o.optString("uuid"),
                name = o.optString("name"),
                version = o.optString("version"),
                description = o.optString("description"),
                credits = o.optString("credits"),
                enabled = o.optBoolean("enabled"),
                pinned = o.optBoolean("pinned"),
            )
        )
    }
}

/** Имя выбранного файла: SAF отдаёт URI, имя лежит в DISPLAY_NAME. */
private fun displayName(context: Context, uri: Uri): String? =
    context.contentResolver.query(uri, null, null, null, null)?.use { cursor ->
        val index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
        if (index >= 0 && cursor.moveToFirst()) cursor.getString(index) else null
    }

/**
 * Плагины: список, загрузка .py с телефона, включение/выключение,
 * закрепление и удаление. Раньше загрузка была только через Telegram —
 * теперь всё делается здесь, без ПУ.
 */
@Composable
fun PluginsScreen(api: CardinalApi) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var items by remember { mutableStateOf<List<PluginItem>>(emptyList()) }
    var running by remember { mutableStateOf(false) }
    var loaded by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<String?>(null) }

    suspend fun load() {
        try {
            val json = api.plugins()
            items = parsePlugins(json.optJSONArray("plugins") ?: JSONArray())
            running = json.optBoolean("running", false)
            error = null
        } catch (e: Exception) {
            error = e.message ?: "сервер не отвечает"
        }
        loaded = true
    }

    LaunchedEffect(Unit) { load() }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        scope.launch {
            busy = true
            message = null
            try {
                val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                    ?: throw IllegalStateException("не удалось прочитать файл")
                val name = displayName(context, uri) ?: "plugin.py"
                api.uploadPlugin(name, bytes)
                message = "Плагин «$name» загружен"
                load()
            } catch (e: Exception) {
                message = e.message ?: "не удалось загрузить плагин"
            }
            busy = false
        }
    }

    fun act(action: String, uuid: String) {
        scope.launch {
            busy = true
            message = null
            try {
                api.pluginAction(action, uuid)
                load()
            } catch (e: Exception) {
                message = e.message ?: "не удалось выполнить действие"
            }
            busy = false
        }
    }

    Column(Modifier.fillMaxSize()) {
        // Шапка: заголовок + загрузка файла.
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 12.dp, end = 12.dp, top = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                "Плагины",
                style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.onSurface,
            )
            AccentButton(if (busy) "Загружаю…" else "Загрузить .py", enabled = !busy) {
                picker.launch(arrayOf("*/*"))
            }
        }

        Text(
            if (running) "Бот запущен — плагин заработает сразу после загрузки"
            else "Бот не запущен — запустите его на вкладке «Статус», плагин подхватится при старте",
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 4.dp),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        message?.let {
            Text(
                it,
                modifier = Modifier.padding(horizontal = 14.dp),
                style = MaterialTheme.typography.bodySmall,
                color = if (it.startsWith("Плагин")) OkGreen else MaterialTheme.colorScheme.error,
            )
        }
        error?.let {
            Text(
                it,
                modifier = Modifier.padding(horizontal = 14.dp),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.error,
            )
        }

        Column(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
        ) {
            when {
                !loaded && error == null -> EmptyHint("Загружаю плагины…")

                items.isEmpty() && error != null ->
                    EmptyHint("Сервер не отвечает — проверьте вкладку «Статус»")

                items.isEmpty() ->
                    EmptyHint("Плагинов нет. Нажмите «Загрузить .py» и выберите файл с телефона")

                else -> items.forEach { plugin ->
                    key(plugin.uuid) {
                        PluginCard(plugin = plugin, busy = busy, onAction = { act(it, plugin.uuid) })
                    }
                }
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}

@Composable
private fun PluginCard(plugin: PluginItem, busy: Boolean, onAction: (String) -> Unit) {
    var confirmDelete by remember(plugin.uuid) { mutableStateOf(false) }

    CardSection(
        title = "${plugin.name} ${plugin.version}".trim(),
        subtitle = if (plugin.description.isBlank()) null else plugin.description,
        trailing = {
            StatusPill(
                text = if (plugin.enabled) "включён" else "выключен",
                color = if (plugin.enabled) OkGreen else MaterialTheme.colorScheme.outline,
            )
        },
    ) {
        KeyValue("UUID", plugin.uuid)
        if (plugin.credits.isNotBlank()) KeyValue("Автор", plugin.credits)
        if (plugin.pinned) KeyValue("Порядок", "закреплён сверху")

        SettingRow(
            title = "Включён",
            hint = if (plugin.enabled) "Хендлеры плагина выполняются"
            else "Плагин загружен, но выключен",
            checked = plugin.enabled,
            enabled = !busy,
            onCheckedChange = { onAction("toggle") },
        )
        SettingRow(
            title = "Закрепить сверху",
            checked = plugin.pinned,
            enabled = !busy,
            onCheckedChange = { onAction("pin") },
        )

        Spacer(Modifier.height(6.dp))
        GhostButton(
            if (confirmDelete) "Точно удалить?" else "Удалить",
            enabled = !busy,
            modifier = Modifier.fillMaxWidth(),
        ) {
            if (confirmDelete) onAction("delete") else confirmDelete = true
        }
    }
}
