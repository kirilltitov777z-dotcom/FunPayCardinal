package ru.cardinal.mobile.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.OpenInNew
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Surface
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import ru.cardinal.mobile.net.CardinalApi
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private const val KEY_TG_EXTERNAL = "tg_external"
private const val TG_POLL_MS = 2500L

private fun tsText(ts: Long): String =
    SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date(ts))

/**
 * Чат с Telegram-ботом Кардинала: сообщения хранит и показывает мост
 * в движке (app/tgbridge.py), поэтому второй поллинг нигде не конфликтует.
 * Режим «В приложении» / «В Telegram» — на выбор.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TgScreen(api: CardinalApi, onRestartEngine: () -> Unit = {}) {
    val context = LocalContext.current
    val prefs = remember {
        context.getSharedPreferences("cardinal", Context.MODE_PRIVATE)
    }
    val scope = rememberCoroutineScope()

    var external by remember { mutableStateOf(prefs.getBoolean(KEY_TG_EXTERNAL, false)) }
    var info by remember { mutableStateOf<JSONObject?>(null) }
    var messages by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var seq by remember { mutableStateOf(0L) }
    var input by remember { mutableStateOf("") }
    var sending by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val listState = rememberLazyListState()

    // Пароль входа в ПУ Telegram — задаётся здесь же, без правки конфига.
    var passStatus by remember { mutableStateOf<JSONObject?>(null) }
    var passOpen by remember { mutableStateOf(false) }
    var password by remember { mutableStateOf("") }
    var showPassword by remember { mutableStateOf(false) }
    var passBusy by remember { mutableStateOf(false) }
    var passMessage by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) {
        runCatching { passStatus = api.tgPasswordStatus() }
        while (true) {
            try {
                info = api.tgInfo()
                val batch = api.tgMessages(seq)
                if (batch.optLong("seq", 0) < seq) messages = emptyList() // движок перезапустился
                seq = batch.optLong("seq", 0)
                val items = batch.optJSONArray("items")
                if (items != null && items.length() > 0) {
                    val next = messages.toMutableList()
                    for (i in 0 until items.length()) next.add(items.getJSONObject(i))
                    messages = next.takeLast(300)
                }
            } catch (_: Exception) {
                // процесс движка перезапускается — просто ждём следующего круга
            }
            delay(TG_POLL_MS)
        }
    }

    LaunchedEffect(messages.size) {
        if (messages.isNotEmpty()) listState.animateScrollToItem(messages.size - 1)
    }

    fun send() {
        val text = input.trim()
        if (text.isEmpty() || sending) return
        scope.launch {
            sending = true
            error = null
            try {
                api.tgSend(text)
                input = ""
            } catch (e: Exception) {
                error = e.message ?: "не удалось отправить"
            }
            sending = false
        }
    }

    fun openTelegram() {
        val username = info?.optString("username").orEmpty()
        val url = if (username.isNotBlank()) "https://t.me/$username" else "https://t.me"
        runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
            .onFailure { error = "Telegram не установлен" }
    }

    fun savePassword(clear: Boolean = false) {
        if (passBusy || (!clear && password.isBlank())) return
        scope.launch {
            passBusy = true
            passMessage = null
            try {
                val result = api.setTgPassword(if (clear) "" else password)
                // Статус читаем до перезапуска движка — после recycle порт
                // несколько секунд недоступен, а ответ уже сохранён на диске.
                runCatching { passStatus = api.tgPasswordStatus() }
                password = ""
                passMessage = when {
                    !result.optBoolean("set") -> "Пароль сброшен — вход по паролю закрыт"
                    else -> "Пароль задан — перезапускаю движок"
                }
                passOpen = false
                if (result.optBoolean("restart")) onRestartEngine()
            } catch (e: Exception) {
                // Сообщение об ошибке API приходит как текст ошибки ответа.
                passMessage = e.message ?: "не удалось сохранить пароль"
            }
            passBusy = false
        }
    }

    val tg = info
    val enabled = tg?.optBoolean("enabled") ?: false
    val username = tg?.optString("username").orEmpty()

    Column(
        modifier = Modifier
            .fillMaxSize()
            .imePadding(),
    ) {
        AppTopBar(
            title = "Telegram",
            subtitle = when {
                tg == null -> "движок запускается…"
                enabled && username.isNotBlank() -> "@$username"
                enabled -> "бот подключён"
                else -> "выключен"
            },
            actions = {
                IconButton(onClick = { openTelegram() }) {
                    Icon(Icons.Filled.OpenInNew, contentDescription = "Открыть Telegram")
                }
            },
        )

        CardSection(
            title = "Telegram",
            subtitle = when {
                tg == null -> "Движок запускается…"
                enabled && username.isNotBlank() -> "Бот @$username"
                enabled -> "Бот подключён"
                else -> tg.optString("reason").ifBlank { "Telegram выключен" }
            },
            trailing = {
                when {
                    tg == null -> StatusPill("…", MaterialTheme.colorScheme.outline)
                    enabled -> StatusPill("на связи", statusOk())
                    else -> StatusPill("выключен", statusErr())
                }
            },
        ) {
            SingleChoiceSegmentedButtonRow(modifier = Modifier.fillMaxWidth()) {
                SegmentedButton(
                    selected = !external,
                    onClick = {
                        external = false
                        prefs.edit().putBoolean(KEY_TG_EXTERNAL, false).apply()
                    },
                    shape = SegmentedButtonDefaults.itemShape(index = 0, count = 2),
                ) { Text("В приложении", style = MaterialTheme.typography.labelMedium) }
                SegmentedButton(
                    selected = external,
                    onClick = {
                        external = true
                        prefs.edit().putBoolean(KEY_TG_EXTERNAL, true).apply()
                    },
                    shape = SegmentedButtonDefaults.itemShape(index = 1, count = 2),
                ) { Text("В Telegram", style = MaterialTheme.typography.labelMedium) }
            }

            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AccentButton(
                    "Открыть Telegram",
                    enabled = true,
                    modifier = Modifier.weight(1f),
                ) { openTelegram() }
            }
        }

        // -------------------------------------------------------------- //
        //  Пароль входа в Telegram-ПУ: задаётся прямо в приложении.
        // -------------------------------------------------------------- //
        CardSection(
            title = "Пароль ПУ",
            subtitle = when {
                passStatus == null -> "Проверяю…"
                passStatus?.optBoolean("set") == true -> "Вход в ПУ по команде /menu"
                else -> "Пароль не задан — вход в ПУ закрыт"
            },
            trailing = {
                when {
                    passStatus == null -> StatusPill("…", MaterialTheme.colorScheme.outline)
                    passStatus?.optBoolean("set") == true &&
                            passStatus?.optBoolean("usable") == true ->
                        StatusPill("задан", statusOk())

                    passStatus?.optBoolean("set") == true ->
                        StatusPill("старый хеш", statusWarn())

                    else -> StatusPill("не задан", statusErr())
                }
            },
        ) {
            if (passStatus?.optBoolean("set") == true &&
                passStatus?.optBoolean("usable") == false
            ) {
                Text(
                    "Пароль записан bcrypt-хешем, который не проверить в Android-сборке — задайте его заново",
                    style = MaterialTheme.typography.bodySmall,
                    color = statusWarn(),
                )
                Spacer(Modifier.height(6.dp))
            }

            Spacer(Modifier.height(4.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AccentButton(
                    if (passOpen) "Свернуть" else "Задать пароль",
                    enabled = !passBusy,
                    modifier = Modifier.weight(1f),
                ) { passOpen = !passOpen }
                if (passStatus?.optBoolean("set") == true) {
                    GhostButton(
                        "Сбросить",
                        enabled = !passBusy,
                        modifier = Modifier.weight(1f),
                    ) { savePassword(clear = true) }
                }
            }

            if (passOpen) {
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it },
                    modifier = Modifier.fillMaxWidth(),
                    label = { Text("Новый пароль") },
                    placeholder = { Text("Минимум 8 символов, буквы и цифра") },
                    singleLine = true,
                    visualTransformation = if (showPassword) VisualTransformation.None
                    else PasswordVisualTransformation(),
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    "От 8 символов: заглавная, строчная буква и цифра. После сохранения бот перезапустится, пароль хранится хешем.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    GhostButton(
                        if (showPassword) "Скрыть" else "Показать",
                        modifier = Modifier.weight(1f),
                    ) { showPassword = !showPassword }
                    AccentButton(
                        "Сохранить",
                        enabled = !passBusy && password.isNotBlank(),
                        modifier = Modifier.weight(1f),
                    ) { savePassword() }
                }
            }

            passMessage?.let { text ->
                Spacer(Modifier.height(8.dp))
                Text(
                    text,
                    style = MaterialTheme.typography.bodySmall,
                    color = if (text.startsWith("Пароль")) statusOk() else statusErr(),
                )
            }
        }

        error?.let { MessageBar(it, ok = false) }

        when {
            tg == null -> Box(
                modifier = Modifier.fillMaxSize(),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    "Ждём движок…",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            !enabled -> Box(
                modifier = Modifier.fillMaxSize(),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    tg.optString("reason").ifBlank { "Telegram выключен" },
                    modifier = Modifier.padding(24.dp),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            external -> Box(
                modifier = Modifier.fillMaxSize(),
                contentAlignment = Alignment.Center,
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        if (username.isNotBlank()) "Чат открыт в Telegram — @${username}"
                        else "Общение идёт в приложении Telegram",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Spacer(Modifier.height(12.dp))
                    GhostButton("Открыть чат") { openTelegram() }
                }
            }

            else -> {
                // ------------------------------------------------------ //
                //  Лента сообщений
                // ------------------------------------------------------ //
                LazyColumn(
                    state = listState,
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    if (messages.isEmpty()) {
                        item {
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(top = 48.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(
                                    "Напишите боту в Telegram — ответы появятся здесь.",
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                        }
                    }
                    items(messages, key = { it.optLong("seq") }) { msg ->
                        TgBubble(msg)
                    }
                }

                // ------------------------------------------------------ //
                //  Поле ввода
                // ------------------------------------------------------ //
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    androidx.compose.material3.OutlinedTextField(
                        value = input,
                        onValueChange = { input = it },
                        modifier = Modifier.weight(1f),
                        placeholder = { Text("Сообщение боту") },
                        maxLines = 3,
                    )
                    AccentButton("Отправить", enabled = !sending && input.isNotBlank()) { send() }
                }
            }
        }
    }
}

@Composable
private fun TgBubble(msg: JSONObject) {
    val out = msg.optBoolean("out")
    val text = msg.optString("text")
    val ts = msg.optLong("ts", 0L)
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = if (out) Arrangement.End else Arrangement.Start,
    ) {
        Surface(
            color = if (out) MaterialTheme.colorScheme.primaryContainer
            else MaterialTheme.colorScheme.surfaceVariant,
            shape = RoundedCornerShape(
                topStart = 14.dp,
                topEnd = 14.dp,
                bottomStart = if (out) 14.dp else 4.dp,
                bottomEnd = if (out) 4.dp else 14.dp,
            ),
            modifier = Modifier.widthIn(max = 300.dp),
        ) {
            Column(modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp)) {
                Text(text, style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.height(2.dp))
                Text(
                    (if (out) "вы · " else "") + tsText(ts),
                    style = MaterialTheme.typography.labelMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}
