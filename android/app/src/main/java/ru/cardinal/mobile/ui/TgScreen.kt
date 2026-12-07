package ru.cardinal.mobile.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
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
 * Свои реплики — в фирменном градиенте справа, чужие — на графите слева.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TgScreen(api: CardinalApi) {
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

    LaunchedEffect(Unit) {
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
                    Icon(
                        Icons.Filled.OpenInNew,
                        contentDescription = "Открыть Telegram",
                        tint = MaterialTheme.colorScheme.primary,
                    )
                }
            },
        )

        CardSection(
            title = "Мост",
            subtitle = when {
                tg == null -> "Движок запускается…"
                enabled && username.isNotBlank() -> "Бот @$username"
                enabled -> "Бот подключён"
                else -> tg.optString("reason").ifBlank { "Telegram выключен" }
            },
            trailing = {
                when {
                    tg == null -> StatusPill("…", MaterialTheme.colorScheme.outline)
                    enabled -> StatusPill("на связи", OkGreen)
                    else -> StatusPill("выключен", ErrRed)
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
                    label = { Text("В приложении", style = MaterialTheme.typography.labelMedium) },
                )
                SegmentedButton(
                    selected = external,
                    onClick = {
                        external = true
                        prefs.edit().putBoolean(KEY_TG_EXTERNAL, true).apply()
                    },
                    shape = SegmentedButtonDefaults.itemShape(index = 1, count = 2),
                    label = { Text("В Telegram", style = MaterialTheme.typography.labelMedium) },
                )
            }

            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AccentButton(
                    "Открыть Telegram",
                    enabled = true,
                    modifier = Modifier.weight(1f),
                ) { openTelegram() }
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
                        .padding(horizontal = 14.dp),
                    verticalArrangement = Arrangement.spacedBy(7.dp),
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
                                    "Пока пусто. Напишите боту в Telegram — сообщения\n" +
                                        "появятся здесь, и можно будет отвечать отсюда.",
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
                        .padding(horizontal = 14.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    androidx.compose.material3.OutlinedTextField(
                        value = input,
                        onValueChange = { input = it },
                        modifier = Modifier.weight(1f),
                        placeholder = { Text("Сообщение боту") },
                        maxLines = 3,
                        shape = RoundedCornerShape(16.dp),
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
            color = Color.Transparent,
            shape = RoundedCornerShape(
                topStart = 16.dp,
                topEnd = 16.dp,
                bottomStart = if (out) 16.dp else 5.dp,
                bottomEnd = if (out) 5.dp else 16.dp,
            ),
            border = if (out) null else BorderStroke(
                1.dp,
                MaterialTheme.colorScheme.outlineVariant,
            ),
            modifier = Modifier.widthIn(max = 300.dp),
        ) {
            Column(
                modifier = Modifier
                    .background(
                        if (out) Brush.horizontalGradient(listOf(AccentHot, AccentDeep))
                        else Brush.horizontalGradient(
                            listOf(
                                MaterialTheme.colorScheme.surfaceVariant,
                                MaterialTheme.colorScheme.surface,
                            ),
                        ),
                    )
                    .padding(horizontal = 13.dp, vertical = 9.dp),
            ) {
                Text(
                    text,
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (out) Color.White else MaterialTheme.colorScheme.onSurface,
                )
                Spacer(Modifier.height(3.dp))
                Text(
                    (if (out) "вы · " else "") + tsText(ts),
                    style = MaterialTheme.typography.labelSmall,
                    color = if (out) Color.White.copy(alpha = 0.75f)
                    else MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}
