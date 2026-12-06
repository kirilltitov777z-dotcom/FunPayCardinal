package ru.cardinal.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONObject
import ru.cardinal.mobile.net.ApiException
import ru.cardinal.mobile.net.CardinalApi
import ru.cardinal.mobile.net.FieldError

/** Разобранная схема конфига: секции и их поля в порядке из сервера. */
private data class FieldSpec(
    val name: String,
    val type: String,
    val label: String,
    val hint: String?,
    val options: List<Pair<String, String>>,
)

private data class SectionSpec(
    val key: String,
    val title: String,
    val desc: String?,
    val fields: List<FieldSpec>,
)

private fun parseSchema(raw: JSONObject): List<SectionSpec> {
    val sections = mutableListOf<SectionSpec>()
    val keys = raw.keys()
    while (keys.hasNext()) {
        val key = keys.next()
        val sec = raw.optJSONObject(key) ?: continue
        val fieldContainer = sec.optJSONObject("fields") ?: continue
        val fields = mutableListOf<FieldSpec>()
        val fieldNames = fieldContainer.keys()
        while (fieldNames.hasNext()) {
            val fname = fieldNames.next()
            val spec = fieldContainer.optJSONObject(fname) ?: continue
            val type = spec.optString("type", "text")
            if (type == "hidden") continue
            val options = buildList {
                val arr = spec.optJSONArray("options")
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val pair = arr.optJSONArray(i) ?: continue
                        if (pair.length() >= 2) add(pair.getString(0) to pair.getString(1))
                    }
                }
            }
            fields += FieldSpec(
                name = fname,
                type = type,
                label = spec.optString("label", fname),
                hint = spec.optString("hint").ifBlank { null },
                options = options,
            )
        }
        sections += SectionSpec(
            key = key,
            title = sec.optString("title", key),
            desc = sec.optString("desc").ifBlank { null },
            fields = fields,
        )
    }
    return sections
}

@Composable
fun ConfigScreen(api: CardinalApi) {
    val scope = rememberCoroutineScope()
    var sections by remember { mutableStateOf<List<SectionSpec>>(emptyList()) }
    var values by remember { mutableStateOf<Map<String, Map<String, String>>>(emptyMap()) }
    var rawMode by remember { mutableStateOf(false) }
    var rawText by remember { mutableStateOf("") }
    var loading by remember { mutableStateOf(true) }
    var saving by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    var fieldErrors by remember { mutableStateOf<List<FieldError>>(emptyList()) }
    var exists by remember { mutableStateOf(false) }

    suspend fun load() {
        loading = true
        try {
            val cfg = api.config()
            sections = parseSchema(cfg.optJSONObject("schema") ?: JSONObject())
            val vals = cfg.optJSONObject("values") ?: JSONObject()
            val map = mutableMapOf<String, Map<String, String>>()
            val sit = vals.keys()
            while (sit.hasNext()) {
                val sec = sit.next()
                val row = vals.optJSONObject(sec) ?: continue
                val out = mutableMapOf<String, String>()
                val fit = row.keys()
                while (fit.hasNext()) {
                    val f = fit.next()
                    out[f] = row.opt(f)?.toString() ?: ""
                }
                map[sec] = out
            }
            values = map
            exists = cfg.optBoolean("exists", false)
            if (rawMode) rawText = api.configRaw()
            message = null
            fieldErrors = emptyList()
        } catch (e: Exception) {
            message = e.message ?: "не удалось прочитать конфиг"
        }
        loading = false
    }

    LaunchedEffect(Unit) { load() }

    fun edit(section: String, field: String, v: String) {
        val cur = values.toMutableMap()
        val row = (cur[section] ?: emptyMap()).toMutableMap()
        row[field] = v
        cur[section] = row
        values = cur
    }

    fun save() {
        scope.launch {
            saving = true
            message = null
            fieldErrors = emptyList()
            try {
                if (rawMode) {
                    api.saveRaw(rawText)
                } else {
                    val payload = JSONObject()
                    for ((sec, row) in values) {
                        val obj = JSONObject()
                        for ((f, v) in row) obj.put(f, v)
                        payload.put(sec, obj)
                    }
                    api.saveConfig(payload)
                    api.configReload()
                }
                message = "Конфиг сохранён"
            } catch (e: ApiException) {
                fieldErrors = e.errors
                message = e.message
            } catch (e: Exception) {
                message = e.message ?: "не удалось сохранить"
            }
            saving = false
            if (message == "Конфиг сохранён") load()
        }
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(bottom = 24.dp),
    ) {
        CardSection(
            title = "Конфиг",
            subtitle = if (exists) "configs/_main.cfg" else "файл ещё не создан — сохраните форму",
            trailing = {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Как есть", style = MaterialTheme.typography.labelMedium)
                    Spacer(Modifier.width(6.dp))
                    Switch(checked = rawMode, onCheckedChange = {
                        rawMode = it
                        if (it) scope.launch { runCatching { rawText = api.configRaw() } }
                    })
                }
            },
        ) {
            when {
                loading -> Text("Загружаю схему…", color = MaterialTheme.colorScheme.onSurfaceVariant)

                rawMode -> OutlinedTextField(
                    value = rawText,
                    onValueChange = { rawText = it },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(360.dp),
                    textStyle = MaterialTheme.typography.bodyMedium.copy(fontFamily = FontFamily.Monospace),
                )

                else -> Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
                    sections.forEach { section ->
                        Column {
                            Text(
                                section.title,
                                style = MaterialTheme.typography.titleMedium,
                                color = MaterialTheme.colorScheme.primary,
                            )
                            section.desc?.let {
                                Text(
                                    it,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                            Spacer(Modifier.height(8.dp))
                            section.fields.forEach { field ->
                                FieldRow(
                                    spec = field,
                                    value = values[section.key]?.get(field.name) ?: "",
                                    isError = fieldErrors.any {
                                        it.section == section.key && it.field == field.name
                                    },
                                    onChange = { edit(section.key, field.name, it) },
                                )
                                Spacer(Modifier.height(8.dp))
                            }
                        }
                    }
                }
            }

            message?.let {
                Spacer(Modifier.height(10.dp))
                Text(
                    it,
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (it == "Конфиг сохранён") OkGreen else MaterialTheme.colorScheme.error,
                )
            }

            Spacer(Modifier.height(12.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AccentButton(
                    "Сохранить",
                    enabled = !saving && !loading,
                    modifier = Modifier.weight(1f),
                ) { save() }
                GhostButton("Перечитать", enabled = !saving && !loading, modifier = Modifier.weight(1f)) {
                    scope.launch { load() }
                }
            }
        }
    }
}

@Composable
private fun FieldRow(
    spec: FieldSpec,
    value: String,
    isError: Boolean,
    onChange: (String) -> Unit,
) {
    when (spec.type) {
        "toggle" -> Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text(spec.label, style = MaterialTheme.typography.bodyMedium)
                spec.hint?.let {
                    Text(
                        it,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
            Switch(
                checked = value == "1",
                onCheckedChange = { onChange(if (it) "1" else "0") },
            )
        }

        "select" -> {
            var expanded by remember { mutableStateOf(false) }
            Column {
                Text(
                    spec.label,
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Spacer(Modifier.height(4.dp))
                Box {
                    OutlinedButton(
                        onClick = { expanded = true },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(6.dp),
                    ) {
                        val current = spec.options.firstOrNull { it.first == value }?.second ?: value
                        Text(current, modifier = Modifier.weight(1f))
                        Icon(
                            imageVector = if (expanded) Icons.Filled.KeyboardArrowUp
                            else Icons.Filled.KeyboardArrowDown,
                            contentDescription = null,
                        )
                    }
                    DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                        spec.options.forEach { (v, label) ->
                            DropdownMenuItem(
                                text = { Text(label) },
                                onClick = {
                                    onChange(v)
                                    expanded = false
                                },
                            )
                        }
                    }
                }
            }
        }

        "number" -> OutlinedTextField(
            value = value,
            onValueChange = { onChange(it) },
            modifier = Modifier.fillMaxWidth(),
            label = { Text(spec.label) },
            isError = isError,
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        )

        else -> {
            val hint = spec.hint
            val placeholder: (@Composable () -> Unit)? =
                if (hint == null) null else { { Text(hint) } }
            OutlinedTextField(
                value = value,
                onValueChange = onChange,
                modifier = Modifier.fillMaxWidth(),
                label = { Text(spec.label) },
                placeholder = placeholder,
                isError = isError,
                singleLine = spec.type != "area",
                minLines = if (spec.type == "area") 3 else 1,
                maxLines = if (spec.type == "area") 8 else 1,
            )
        }
    }
}
