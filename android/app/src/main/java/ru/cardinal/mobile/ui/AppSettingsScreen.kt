package ru.cardinal.mobile.ui

import android.os.Build
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp

/**
 * Настройки самого приложения (не бота): оформление, автозапуск движка,
 * уведомления, адрес встроенного сервера и сведения о сборке.
 *
 * Экран открывается иконкой шестерёнки в шапке «Статус» — это действие
 * текущего контекста, а не отдельный пункт нижней навигации.
 */
@Composable
fun AppSettingsScreen(
    onBack: () -> Unit,
    themeMode: String,
    onThemeModeChange: (String) -> Unit,
    dynamicColor: Boolean,
    onDynamicColorChange: (Boolean) -> Unit,
    autoStart: Boolean,
    onAutoStartChange: (Boolean) -> Unit,
    notifGranted: Boolean,
    onRequestNotif: () -> Unit,
    serverUrl: String,
    onServerUrlChange: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val version = remember(context) {
        runCatching {
            context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "—"
        }.getOrElse { "—" }
    }
    var urlField by remember(serverUrl) { mutableStateOf(serverUrl) }
    var saved by remember { mutableStateOf(false) }

    Column(modifier.fillMaxSize()) {
        AppTopBar(
            title = "Настройки приложения",
            subtitle = "клиент FunPayCardinal",
            onBack = onBack,
        )

        Column(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
        ) {
            // ---------------------------------------------------------- //
            //  Оформление
            // ---------------------------------------------------------- //
            CardSection(title = "Оформление", subtitle = "Применяется сразу") {
                GroupLabel("Тема")
                ThemeOption("Системная", themeMode == "system") { onThemeModeChange("system") }
                ThemeOption("Светлая", themeMode == "light") { onThemeModeChange("light") }
                ThemeOption("Тёмная", themeMode == "dark") { onThemeModeChange("dark") }

                Spacer(Modifier.height(8.dp))
                SettingRow(
                    title = "Динамические цвета",
                    hint = "Material You — палитра из ваших обоев",
                    checked = dynamicColor,
                    enabled = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S,
                    onCheckedChange = onDynamicColorChange,
                )
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) {
                    Text(
                        "Нужен Android 12 или новее — пока работает синяя тема приложения",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }

            // ---------------------------------------------------------- //
            //  Приложение
            // ---------------------------------------------------------- //
            CardSection(title = "Приложение") {
                SettingRow(
                    title = "Запускать движок при открытии",
                    hint = "сервер и бот поднимаются без лишнего тапа",
                    checked = autoStart,
                    onCheckedChange = onAutoStartChange,
                )
                Spacer(Modifier.height(6.dp))
                KeyValue("Уведомления", if (notifGranted) "разрешены" else "запрещены")
                if (!notifGranted) {
                    Spacer(Modifier.height(8.dp))
                    GhostButton("Разрешить уведомления", modifier = Modifier.fillMaxWidth()) {
                        onRequestNotif()
                    }
                }
            }

            // ---------------------------------------------------------- //
            //  Соединение
            // ---------------------------------------------------------- //
            CardSection(title = "Соединение", subtitle = "Адрес встроенного сервера") {
                OutlinedTextField(
                    value = urlField,
                    onValueChange = {
                        urlField = it
                        saved = false
                    },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    label = { Text("URL сервера") },
                    placeholder = { Text("http://127.0.0.1:8765") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                )
                Spacer(Modifier.height(8.dp))
                AccentButton(
                    if (saved) "Сохранено" else "Сохранить адрес",
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    val normalized = urlField.trim().ifBlank { serverUrl }
                    urlField = normalized
                    if (normalized != serverUrl) {
                        onServerUrlChange(normalized)
                    }
                    saved = true
                }
            }

            // ---------------------------------------------------------- //
            //  О приложении
            // ---------------------------------------------------------- //
            CardSection(title = "О приложении") {
                KeyValue("Версия", version)
                KeyValue("Пакет", "ru.cardinal.mobile")
                KeyValue("Движок", "Python 3.10 · Chaquopy")
                KeyValue("Сервер", serverUrl)
            }

            Spacer(Modifier.height(16.dp))
        }
    }
}

/** Строка выбора темы: радио-кнопка, подпись, цель нажатия не меньше 48dp. */
@Composable
private fun ThemeOption(label: String, selected: Boolean, onSelect: () -> Unit) {
    val content = if (selected) MaterialTheme.colorScheme.onSurface
    else MaterialTheme.colorScheme.onSurfaceVariant
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(12.dp))
            .clickable(onClick = onSelect)
            .padding(horizontal = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected = selected, onClick = onSelect)
        Spacer(Modifier.width(4.dp))
        Text(label, style = MaterialTheme.typography.bodyMedium, color = content)
    }
}
