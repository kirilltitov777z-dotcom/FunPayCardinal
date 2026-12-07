package ru.cardinal.mobile.ui

import android.os.Handler
import android.os.Looper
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import org.json.JSONArray
import ru.cardinal.mobile.net.CardinalApi
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private data class LogLine(val level: String, val text: String, val ts: Double)

private val timeFormat = SimpleDateFormat("HH:mm:ss", Locale.getDefault())

private fun levelColor(level: String): Color = when (level) {
    "err" -> ErrRed
    "bot" -> OkGreen
    "warn" -> WarnAmber
    else -> Color.Unspecified
}

private fun levelTag(level: String): String = when (level) {
    "err" -> "ERR"
    "bot" -> "BOT"
    "warn" -> "WRN"
    else -> "OUT"
}

/**
 * Журнал в «терминальном» виде: моноширинный поток на почти чёрной панели,
 * цветные теги уровней, живой статус потока в шапке.
 */
@Composable
fun LogsScreen(api: CardinalApi) {
    val scope = rememberCoroutineScope()
    val mainHandler = Handler(Looper.getMainLooper())
    var lines by remember { mutableStateOf<List<LogLine>>(emptyList()) }
    var botRunning by remember { mutableStateOf<Boolean?>(null) }
    var connected by remember { mutableStateOf(false) }
    var reconnect by remember { mutableStateOf(0) }
    val listState = rememberLazyListState()

    DisposableEffect(api.server(), reconnect) {
        var close: (() -> Unit)? = null
        close = api.stream(
            onEvent = { _, arr ->
                mainHandler.post { lines = mergeLogs(lines, arr) }
            },
            onStatus = { obj ->
                mainHandler.post {
                    botRunning = obj.optBoolean("running")
                    connected = true
                }
            },
            onEnd = {
                mainHandler.post {
                    connected = false
                    mainHandler.postDelayed({ reconnect++ }, 3000)
                }
            },
        )
        onDispose { close?.invoke() }
    }

    LaunchedEffect(lines.size) {
        if (lines.isNotEmpty()) listState.animateScrollToItem(lines.lastIndex)
    }

    Column(Modifier.fillMaxSize()) {
        AppTopBar(
            title = "Журнал",
            subtitle = when {
                connected -> if (botRunning == true) "поток живой, бот работает" else "поток живой"
                else -> "нет потока — переподключусь сам"
            },
            actions = {
                IconButton(onClick = { lines = emptyList() }) {
                    Icon(
                        Icons.Filled.Delete,
                        contentDescription = "Очистить",
                        tint = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                IconButton(
                    onClick = {
                        scope.launch {
                            try {
                                val res = api.logs(0)
                                lines = mergeLogs(emptyList(), res.optJSONArray("items") ?: JSONArray())
                            } catch (_: Exception) {
                            }
                        }
                    },
                ) {
                    Icon(
                        Icons.Filled.Refresh,
                        contentDescription = "Обновить",
                        tint = MaterialTheme.colorScheme.primary,
                    )
                }
            },
        )

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = 14.dp),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 6.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                StatusPill(
                    text = when {
                        connected -> if (botRunning == true) "бот работает" else "подключён"
                        else -> "нет потока"
                    },
                    color = if (connected) OkGreen else ErrRed,
                )
                Text(
                    "последние 500 строк",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            if (lines.isEmpty()) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Text(
                        "Журнал пуст — запустите бота на вкладке «Статус»",
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            } else {
                Surface(
                    modifier = Modifier.fillMaxSize(),
                    shape = MaterialTheme.shapes.large,
                    color = MaterialTheme.colorScheme.surfaceVariant,
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                ) {
                    LazyColumn(
                        state = listState,
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(horizontal = 10.dp, vertical = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        items(lines, key = { it.ts.toString() + it.hashCode() }) { line ->
                            val color = levelColor(line.level)
                            Row {
                                Text(
                                    timeFormat.format(Date((line.ts * 1000).toLong())),
                                    style = MaterialTheme.typography.bodySmall,
                                    fontFamily = FontFamily.Monospace,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.7f),
                                )
                                Spacer(Modifier.width(8.dp))
                                Text(
                                    levelTag(line.level),
                                    style = MaterialTheme.typography.bodySmall,
                                    fontFamily = FontFamily.Monospace,
                                    color = if (color == Color.Unspecified) {
                                        MaterialTheme.colorScheme.onSurfaceVariant
                                    } else color,
                                )
                                Spacer(Modifier.width(8.dp))
                                Text(
                                    line.text,
                                    modifier = Modifier.weight(1f),
                                    style = MaterialTheme.typography.bodySmall,
                                    fontFamily = FontFamily.Monospace,
                                    color = if (color == Color.Unspecified) {
                                        MaterialTheme.colorScheme.onSurface
                                    } else color,
                                )
                            }
                        }
                    }
                }
            }
            Spacer(Modifier.height(12.dp))
        }
    }
}

/** Сливает свежие строки журнала в имеющиеся, обрезая хвост по лимиту. */
private fun mergeLogs(current: List<LogLine>, arr: JSONArray): List<LogLine> {
    if (arr.length() == 0) return current
    val fresh = buildList {
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            add(
                LogLine(
                    level = o.optString("level", "out"),
                    text = o.optString("text"),
                    ts = o.optDouble("ts", 0.0),
                )
            )
        }
    }
    val merged = (current + fresh).takeLast(500)
    return merged
}
