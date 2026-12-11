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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Upload
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import ru.cardinal.mobile.net.CardinalApi

private data class PluginCommand(val command: String, val description: String)

/** Поле настроек плагина: ключ, значение, признак секрета и JSON-структуры. */
private data class SettingField(
    val key: String,
    val value: String,
    val secret: Boolean = false,
    val structured: Boolean = false,
)

private data class PluginItem(
    val uuid: String,
    val name: String,
    val version: String,
    val description: String,
    val credits: String,
    val enabled: Boolean,
    val pinned: Boolean,
    val settingsPage: Boolean,
    val commands: List<PluginCommand>,
)

private fun parsePlugins(arr: JSONArray): List<PluginItem> = buildList {
    for (i in 0 until arr.length()) {
        val o = arr.optJSONObject(i) ?: continue
        val commands = buildList {
            val raw = o.optJSONArray("commands") ?: JSONArray()
            for (j in 0 until raw.length()) {
                val c = raw.optJSONObject(j) ?: continue
                add(PluginCommand(c.optString("command"), c.optString("description")))
            }
        }
        add(
            PluginItem(
                uuid = o.optString("uuid"),
                name = o.optString("name"),
                version = o.optString("version"),
                description = o.optString("description"),
                credits = o.optString("credits"),
                enabled = o.optBoolean("enabled"),
                pinned = o.optBoolean("pinned"),
                settingsPage = o.optBoolean("settingsPage"),
                commands = commands,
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
 * закрепление и удаление. Тап по плагину открывает его карточку —
 * описание, автор, команды и настройки. Раньше всё это жило только
 * в Telegram-ПУ.
 */
@Composable
fun PluginsScreen(api: CardinalApi, onRestartEngine: () -> Unit = {}) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var items by remember { mutableStateOf<List<PluginItem>>(emptyList()) }
    var selected by remember { mutableStateOf<PluginItem?>(null) }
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
            // Карточка открытого плагина живёт после обновления списка.
            selected = selected?.let { cur -> items.firstOrNull { it.uuid == cur.uuid } ?: null }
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
        if (selected == null) {
            AppTopBar(
                title = "Плагины",
                subtitle = if (running) "бот запущен — плагин подхватится сразу"
                else "бот не запущен — плагин стартует вместе с ним",
                actions = {
                    IconButton(onClick = { picker.launch(arrayOf("*/*")) }, enabled = !busy) {
                        Icon(Icons.Filled.Upload, contentDescription = "Загрузить плагин")
                    }
                },
            )
        } else {
            val plugin = selected
            AppTopBar(
                title = plugin?.name ?: "Плагин",
                subtitle = plugin?.version?.takeIf { it.isNotBlank() },
                onBack = { selected = null },
            )
        }

        message?.let { MessageBar(it, ok = it.startsWith("Плагин")) }
        error?.let { MessageBar(it, ok = false) }

        Column(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
        ) {
            val plugin = selected
            when {
                plugin != null -> PluginDetail(
                    api = api,
                    plugin = plugin,
                    running = running,
                    busy = busy,
                    onAction = { act(it, plugin.uuid) },
                    onMessage = { text, ok -> message = text; error = if (ok) null else text },
                    onRestartEngine = onRestartEngine,
                )

                !loaded && error == null -> EmptyHint("Загружаю плагины…")

                items.isEmpty() && error != null ->
                    EmptyHint("Сервер не отвечает — проверьте вкладку «Статус»")

                items.isEmpty() ->
                    EmptyHint("Плагинов нет — нажмите «Загрузить» вверху")

                else -> {
                    items.forEach { item ->
                        key(item.uuid) {
                            PluginCard(
                                plugin = item,
                                busy = busy,
                                onClick = { selected = item },
                                onAction = { act(it, item.uuid) },
                            )
                        }
                    }
                }
            }
            Spacer(Modifier.height(16.dp))
        }
    }
}

@Composable
private fun PluginCard(
    plugin: PluginItem,
    busy: Boolean,
    onClick: () -> Unit,
    onAction: (String) -> Unit,
) {
    CardSection(
        title = "${plugin.name} ${plugin.version}".trim(),
        subtitle = if (plugin.description.isBlank()) "Нет описания — тапните, чтобы открыть"
        else plugin.description,
        trailing = {
            StatusPill(
                text = if (plugin.enabled) "включён" else "выключен",
                color = if (plugin.enabled) statusOk() else MaterialTheme.colorScheme.outline,
            )
        },
    ) {
        if (plugin.pinned) KeyValue("Порядок", "закреплён сверху")
        if (plugin.commands.isNotEmpty()) KeyValue("Команд", plugin.commands.size.toString())

        Spacer(Modifier.height(6.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AccentButton(
                if (plugin.enabled) "Выключить" else "Включить",
                enabled = !busy,
                modifier = Modifier.weight(1f),
            ) { onAction("toggle") }
            GhostButton("Открыть", enabled = !busy, modifier = Modifier.weight(1f), onClick = onClick)
        }
    }
}

@Composable
private fun PluginDetail(
    api: CardinalApi,
    plugin: PluginItem,
    running: Boolean,
    busy: Boolean,
    onAction: (String) -> Unit,
    onMessage: (String, Boolean) -> Unit,
    onRestartEngine: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var confirmDelete by remember(plugin.uuid) { mutableStateOf(false) }
    // Настройки плагина: файл с парами ключ-значение и режим сырого текста.
    var settings by remember(plugin.uuid) { mutableStateOf<JSONObject?>(null) }
    var fields by remember(plugin.uuid) {
        mutableStateOf<List<SettingField>>(emptyList())
    }
    var revealSecrets by remember(plugin.uuid) { mutableStateOf(false) }
    var newKey by remember(plugin.uuid) { mutableStateOf("") }
    var newValue by remember(plugin.uuid) { mutableStateOf("") }
    var rawMode by remember(plugin.uuid) { mutableStateOf(false) }
    var raw by remember(plugin.uuid) { mutableStateOf("") }
    var saving by remember(plugin.uuid) { mutableStateOf(false) }

    suspend fun loadSettings() {
        try {
            val json = api.pluginSettings(plugin.uuid)
            settings = json
            val arr = json.optJSONArray("entries") ?: JSONArray()
            fields = buildList {
                for (i in 0 until arr.length()) {
                    val row = arr.optJSONObject(i) ?: continue
                    add(
                        SettingField(
                            key = row.optString("key"),
                            value = row.optString("value"),
                            secret = row.optBoolean("secret"),
                            structured = row.optBoolean("structured"),
                        )
                    )
                }
            }
            raw = json.optString("raw", "")
        } catch (e: Exception) {
            onMessage(e.message ?: "не удалось прочитать настройки плагина", false)
        }
    }

    LaunchedEffect(plugin.uuid) { loadSettings() }

    CardSection(
        title = "О плагине",
        subtitle = if (plugin.description.isBlank()) "Описания нет" else plugin.description,
    ) {
        KeyValue("Версия", plugin.version.ifBlank { "—" })
        if (plugin.credits.isNotBlank()) KeyValue("Автор", plugin.credits)
        KeyValue("UUID", plugin.uuid)
        KeyValue(
            "Состояние",
            when {
                plugin.enabled -> "включён"
                else -> "выключен"
            },
        )
        if (!running) {
            Spacer(Modifier.height(4.dp))
            Text(
                "Бот не запущен — плагин заработает после старта на вкладке «Статус»",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }

    CardSection(title = "Команды") {
        if (plugin.commands.isEmpty()) {
            Text(
                "Плагин не регистрирует команд",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        } else {
            plugin.commands.forEach { cmd ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 2.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        "/${cmd.command}",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.primary,
                    )
                    Text(
                        cmd.description.ifBlank { "—" },
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }

    // ------------------------------------------------------------------ //
    //  Настройки плагина — прямо здесь, без Telegram-меню.
    // ------------------------------------------------------------------ //
    CardSection(
        title = "Настройки плагина",
        subtitle = settings?.optString("file")?.ifBlank { null } ?: "Файл настроек",
        trailing = {
            StatusPill(
                text = if (settings?.optBoolean("exists") == true) "файл есть" else "новый файл",
                color = if (settings?.optBoolean("exists") == true) statusOk()
                else MaterialTheme.colorScheme.outline,
            )
        },
    ) {
        val cfg = settings
        if (cfg == null) {
            Text(
                "Загружаю настройки…",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        } else {
            val hint = cfg.optString("hint", "")
            if (hint.isNotBlank()) {
                Text(
                    hint,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Spacer(Modifier.height(8.dp))
            }

            if (rawMode) {
                OutlinedTextField(
                    value = raw,
                    onValueChange = { raw = it },
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("Содержимое файла") },
                    minLines = 5,
                    maxLines = 14,
                )
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AccentButton(
                        "Сохранить текст",
                        enabled = !saving && !busy,
                        modifier = Modifier.weight(1f),
                    ) {
                        scope.launch {
                            saving = true
                            try {
                                val result = api.savePluginSettings(plugin.uuid, raw = raw)
                                loadSettings()
                                onMessage("Файл настроек сохранён — перезапускаю движок", true)
                                if (result.optBoolean("restart")) onRestartEngine()
                            } catch (e: Exception) {
                                onMessage(e.message ?: "не удалось сохранить", false)
                            }
                            saving = false
                        }
                    }
                    GhostButton("По полям", modifier = Modifier.weight(1f)) { rawMode = false }
                }
            } else {
                fields.forEachIndexed { index, field ->
                    OutlinedTextField(
                        value = field.value,
                        onValueChange = { text ->
                            fields = fields.toMutableList().also {
                                it[index] = it[index].copy(value = text)
                            }
                        },
                        modifier = Modifier.fillMaxWidth(),
                        label = {
                            Text(if (field.secret) "${field.key} (скрыт)" else field.key)
                        },
                        singleLine = !field.structured,
                        minLines = if (field.structured) 3 else 1,
                        maxLines = if (field.structured) 10 else 1,
                        visualTransformation = if (field.secret && !revealSecrets)
                            PasswordVisualTransformation()
                        else androidx.compose.ui.text.input.VisualTransformation.None,
                    )
                    Spacer(Modifier.height(4.dp))
                }
                if (fields.any { it.secret }) {
                    GhostButton(
                        if (revealSecrets) "Скрыть ключи" else "Показать ключи",
                        modifier = Modifier.fillMaxWidth(),
                    ) { revealSecrets = !revealSecrets }
                    Spacer(Modifier.height(6.dp))
                }

                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedTextField(
                        value = newKey,
                        onValueChange = { newKey = it },
                        modifier = Modifier.weight(1f),
                        label = { Text("Новый ключ") },
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = newValue,
                        onValueChange = { newValue = it },
                        modifier = Modifier.weight(1f),
                        label = { Text("Значение") },
                        singleLine = true,
                    )
                }
                Spacer(Modifier.height(6.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    GhostButton("Добавить поле", modifier = Modifier.weight(1f)) {
                        val key = newKey.trim()
                        if (key.isNotBlank()) {
                            fields = fields + SettingField(key, newValue)
                            newKey = ""
                            newValue = ""
                        }
                    }
                    GhostButton("Как текст", modifier = Modifier.weight(1f)) { rawMode = true }
                }
                Spacer(Modifier.height(8.dp))
                AccentButton(
                    "Сохранить настройки",
                    enabled = !saving && !busy,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    scope.launch {
                        saving = true
                        try {
                            val values = JSONObject()
                            fields.forEach { field -> values.put(field.key, field.value) }
                            val result = api.savePluginSettings(plugin.uuid, values = values)
                            loadSettings()
                            onMessage("Настройки сохранены — перезапускаю движок", true)
                            if (result.optBoolean("restart")) onRestartEngine()
                        } catch (e: Exception) {
                            onMessage(e.message ?: "не удалось сохранить", false)
                        }
                        saving = false
                    }
                }
            }
        }
    }

    CardSection(title = "Управление") {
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
            if (confirmDelete) "Точно удалить?" else "Удалить плагин",
            enabled = !busy,
            modifier = Modifier.fillMaxWidth(),
        ) {
            if (confirmDelete) onAction("delete") else confirmDelete = true
        }
    }
}
