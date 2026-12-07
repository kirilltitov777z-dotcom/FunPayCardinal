package ru.cardinal.mobile.ui

import android.os.Handler
import android.os.Looper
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
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import ru.cardinal.mobile.net.CardinalApi
import ru.cardinal.mobile.ui.ErrRed
import ru.cardinal.mobile.ui.OkGreen
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private data class LogLine(val level: String, val text: String, val ts: Double)

private val timeFormat = SimpleDateFormat("HH:mm:ss", Locale.getDefault())

private fun levelColor(level: String): Color = when (level) {
    "err" -> ErrRed
    "bot" -> OkGreen
    else -> Color.Unspecified
}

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
                    Icon(Icons.Filled.Delete, contentDescription = "Очистить")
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
                    Icon(Icons.Filled.Refresh, contentDescription = "Обновить")
                }
            },
        )

        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(horizontal = 16.dp),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 8.dp),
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
                    style = MaterialTheme.typography.bodySmall,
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
                LazyColumn(
                    state = listState,
                    modifier = Modifier
                        .fillMaxSize()
                        .background(MaterialTheme.colorScheme.surface, RoundedCornerShape(12.dp))
                        .padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    items(lines, key = { it.ts.toString() + it.hashCode() }) { line ->
                        val color = levelColor(line.level)
                        Row {
                            Text(
                                timeFormat.format(Date((line.ts * 1000).toLong())),
                                style = MaterialTheme.typography.bodySmall,
                                fontFamily = FontFamily.Monospace,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                            Spacer(Modifier.width(8.dp))
                            Text(
                                line.text,
                                style = MaterialTheme.typography.bodySmall,
                                fontFamily = FontFamily.Monospace,
                                color = if (color == Color.Unspecified) MaterialTheme.colorScheme.onSurface else color,
                            )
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
