package ru.cardinal.mobile.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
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
import ru.cardinal.mobile.net.CardinalApi

/**
 * Полные настройки Кардинала — все секции `_main.cfg` с вкладками-пилюлями.
 * Кнопки сохранения вынесены в закреплённую нижнюю панель: они больше не
 * уезжают за конец длинного списка полей. Состояние живёт в [ConfigState].
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ConfigScreen(api: CardinalApi) {
    val scope = rememberCoroutineScope()
    var selected by remember { mutableStateOf<String?>(null) }
    var rawMode by remember { mutableStateOf(false) }
    var rawText by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        if (!ConfigState.loaded && !ConfigState.loading) ConfigState.load(api)
    }

    val sections = ConfigState.sections
    val current = sections.firstOrNull { it.key == selected } ?: sections.firstOrNull()

    fun saveAll() {
        scope.launch {
            saving = true
            val ok = ConfigState.saveAll(api)
            saving = false
            if (ok) ConfigState.load(api)
        }
    }

    Column(Modifier.fillMaxSize()) {
        AppTopBar(
            title = "Настройки",
            subtitle = if (rawMode) "файл _main.cfg целиком" else "секции конфига Кардинала",
            actions = {
                RawModeSwitch(
                    checked = rawMode,
                    onChange = {
                        rawMode = it
                        if (it) scope.launch { runCatching { rawText = api.configRaw() } }
                    },
                )
            },
        )

        ConfigState.message?.let { msg ->
            val ok = msg.contains("сохран") || msg.contains("Сохран") || msg.contains("сброшен")
            MessageBar(msg, ok = ok)
        }

        if (!rawMode && sections.isNotEmpty()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(start = 14.dp, end = 14.dp, top = 4.dp, bottom = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(7.dp),
            ) {
                sections.forEach { sec ->
                    FilterChip(
                        selected = sec.key == current?.key,
                        onClick = { selected = sec.key },
                        label = { Text(sec.title, style = MaterialTheme.typography.labelMedium) },
                        shape = RoundedCornerShape(50),
                        border = BorderStroke(
                            1.dp,
                            if (sec.key == current?.key) MaterialTheme.colorScheme.primary
                            else MaterialTheme.colorScheme.outlineVariant,
                        ),
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = MaterialTheme.colorScheme.primary,
                            selectedLabelColor = MaterialTheme.colorScheme.onPrimary,
                            containerColor = MaterialTheme.colorScheme.surface,
                            labelColor = MaterialTheme.colorScheme.onSurfaceVariant,
                        ),
                    )
                }
            }
        }

        // ---------------------------------------------------------- //
        //  Содержимое
        // ---------------------------------------------------------- //
        Column(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
        ) {
            when {
                ConfigState.loading && !ConfigState.loaded -> EmptyHint("Загружаю настройки…")

                rawMode -> Column(Modifier.padding(14.dp)) {
                    OutlinedTextField(
                        value = rawText,
                        onValueChange = { rawText = it },
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(340.dp),
                        textStyle = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace),
                        label = { Text("_main.cfg") },
                        shape = RoundedCornerShape(14.dp),
                    )
                    Spacer(Modifier.height(10.dp))
                    AccentButton("Сохранить файл", enabled = !saving, modifier = Modifier.fillMaxWidth()) {
                        scope.launch {
                            saving = true
                            try {
                                api.saveRaw(rawText)
                                ConfigState.message = "Файл сохранён"
                                ConfigState.savedAt = System.currentTimeMillis()
                                ConfigState.reset()
                                ConfigState.load(api)
                            } catch (e: Exception) {
                                ConfigState.message = e.message ?: "не удалось сохранить"
                            }
                            saving = false
                        }
                    }
                }

                current == null -> EmptyHint(ConfigState.message ?: "Конфиг не создан — заполните форму")

                else -> {
                    current.desc?.let {
                        Text(
                            it,
                            modifier = Modifier.padding(horizontal = 18.dp, vertical = 2.dp),
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    current.fields.forEach { field ->
                        FieldRow(
                            spec = field,
                            value = ConfigState.values[current.key]?.get(field.name) ?: "",
                            error = ConfigState.fieldErrors
                                .firstOrNull { it.first == "${current.key}.${field.name}" }?.second,
                            onChange = { v ->
                                when (field.type) {
                                    // Тумблеры и списки пишем сразу — не слетают при уходе.
                                    "toggle", "select" -> scope.launch {
                                        ConfigState.saveField(api, current.key, field.name, v)
                                    }

                                    else -> ConfigState.edit(current.key, field.name, v)
                                }
                            },
                        )
                    }

                    // Приветствия: без сброса кулдауна проверить их можно только
                    // через сутки (а при старом поле «Кулдаун, сек» — и того реже).
                    if (current.key == "Greetings") {
                        Spacer(Modifier.height(8.dp))
                        GhostButton(
                            if (saving) "Сбрасываю…" else "Сбросить кулдаун приветствий",
                            enabled = !saving,
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 14.dp),
                        ) {
                            scope.launch {
                                saving = true
                                ConfigState.message = try {
                                    api.greetingsReset()
                                    "Кулдаун сброшен — следующее сообщение получит приветствие"
                                } catch (e: Exception) {
                                    e.message ?: "не удалось сбросить кулдаун"
                                }
                                saving = false
                            }
                        }
                    }
                }
            }
            Spacer(Modifier.height(8.dp))
        }

        // ---------------------------------------------------------- //
        //  Закреплённая панель действий
        // ---------------------------------------------------------- //
        if (!rawMode && ConfigState.loaded) {
            Surface(
                color = MaterialTheme.colorScheme.background,
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .navigationBarsPadding()
                        .padding(horizontal = 14.dp, vertical = 10.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    AccentButton(
                        if (saving) "Сохраняю…" else "Сохранить",
                        enabled = !saving,
                        modifier = Modifier.weight(1f),
                    ) { saveAll() }
                    GhostButton("Перечитать", enabled = !saving, modifier = Modifier.weight(1f)) {
                        scope.launch {
                            ConfigState.reset()
                            ConfigState.load(api)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun RawModeSwitch(checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(
            "Как есть",
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.width(6.dp))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}

@Composable
private fun FieldRow(
    spec: FieldSpec,
    value: String,
    error: String?,
    onChange: (String) -> Unit,
) {
    val isError = error != null
    when (spec.type) {
        "toggle" -> SettingRow(
            title = spec.label,
            hint = spec.hint ?: error,
            checked = value == "1",
            onCheckedChange = { onChange(if (it) "1" else "0") },
        )

        "select" -> SelectRow(spec = spec, value = value, isError = isError, onChange = onChange)

        "number" -> OutlinedTextField(
            value = value,
            onValueChange = onChange,
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp, vertical = 3.dp),
            label = { Text(spec.label) },
            isError = isError,
            singleLine = true,
            shape = RoundedCornerShape(14.dp),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        )

        else -> {
            val hint = spec.hint
            val placeholder: (@Composable () -> Unit)? =
                if (hint == null) null else { { Text(hint) } }
            val supporting: (@Composable () -> Unit)? =
                if (error == null) null else { { Text(error) } }
            OutlinedTextField(
                value = value,
                onValueChange = onChange,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 14.dp, vertical = 3.dp),
                label = { Text(spec.label) },
                placeholder = placeholder,
                isError = isError,
                supportingText = supporting,
                singleLine = spec.type != "area",
                minLines = if (spec.type == "area") 2 else 1,
                maxLines = if (spec.type == "area") 6 else 1,
                shape = RoundedCornerShape(14.dp),
            )
        }
    }
}

@Composable
private fun SelectRow(spec: FieldSpec, value: String, isError: Boolean, onChange: (String) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Column(Modifier.padding(horizontal = 14.dp, vertical = 3.dp)) {
        Box {
            OutlinedTextField(
                value = spec.options.firstOrNull { it.first == value }?.second ?: value,
                onValueChange = {},
                readOnly = true,
                isError = isError,
                modifier = Modifier.fillMaxWidth(),
                label = { Text(spec.label) },
                shape = RoundedCornerShape(14.dp),
                trailingIcon = {
                    Icon(
                        imageVector = if (expanded) Icons.Filled.Check else Icons.Filled.KeyboardArrowDown,
                        contentDescription = null,
                    )
                },
            )
            // Клик по всему полю, не только по иконке.
            Box(
                Modifier
                    .matchParentSize()
                    .clickable { expanded = true },
            )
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
        spec.hint?.let {
            Text(
                it,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}
