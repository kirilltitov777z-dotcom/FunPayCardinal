package ru.cardinal.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import ru.cardinal.mobile.engine.EngineController
import ru.cardinal.mobile.net.CardinalApi

private fun uptimeText(seconds: Double): String {
    val total = seconds.toLong()
    val h = total / 3600
    val m = (total % 3600) / 60
    val s = total % 60
    return if (h > 0) "%d ч %02d мин".format(h, m)
    else if (m > 0) "%d мин %02d с".format(m, s)
    else "%d с".format(s)
}

/**
 * Главный экран: сервер, бот, аккаунт, система. Всё компактно —
 * одна карточка на блок, минимум воздуха, понятные подписи.
 */
@Composable
fun StatusScreen(
    api: CardinalApi,
    serverUrl: String,
    onServerUrlChange: (String) -> Unit,
    engine: EngineController,
) {
    val scope = rememberCoroutineScope()
    var status by remember { mutableStateOf<JSONObject?>(null) }
    var sys by remember { mutableStateOf<JSONObject?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var urlField by remember { mutableStateOf(serverUrl) }
    var showUrl by remember { mutableStateOf(false) }

    suspend fun refresh(silent: Boolean = false) {
        if (!silent) busy = true
        error = null
        try {
            status = api.status()
            sys = runCatching { api.sysInfo() }.getOrNull()
        } catch (e: Exception) {
            error = e.message ?: "сервер не отвечает"
        }
        busy = false
    }

    LaunchedEffect(serverUrl) {
        urlField = serverUrl
        refresh()
    }

    // Движок перезапускается после «Стоп»/«Рестарт» — держим статус живым.
    LaunchedEffect(serverUrl) {
        while (true) {
            delay(3000)
            if (!busy) refresh(silent = true)
        }
    }

    fun act(name: String) {
        scope.launch {
            busy = true
            error = null
            try {
                when (name) {
                    "stop", "restart" -> {
                        // Честная остановка: убиваем процесс движка
                        // (все потоки бота умирают) и поднимаем его заново.
                        engine.recycle(wanted = name == "restart")
                        delay(2500)
                    }

                    else -> {
                        engine.noteWanted(true)
                        if (engine.isRunning()) {
                            api.bot("start")
                        } else {
                            engine.ensureStarted()
                            delay(2500)
                        }
                    }
                }
                refresh()
            } catch (e: Exception) {
                error = e.message ?: "ошибка"
                busy = false
            }
        }
    }

    val bot = status?.optJSONObject("bot")
    val account = status?.optJSONObject("account")
    val configExists = status?.optBoolean("configExists") ?: false
    val running = bot?.optBoolean("running") ?: false
    val engineAlive = engine.isRunning()

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState()),
    ) {
        // ---------------------------------------------------------- //
        //  Движок + сервер
        // ---------------------------------------------------------- //
        CardSection(
            title = "Движок",
            subtitle = if (engineAlive) "Работает в фоне — не закрывается с приложением"
            else "Не запущен — откройте приложение",
            trailing = {
                when {
                    error != null && !engineAlive -> StatusPill("нет связи", ErrRed)
                    engineAlive -> StatusPill("живой", OkGreen)
                    else -> StatusPill("выключен", MaterialTheme.colorScheme.outline)
                }
            },
        ) {
            engine.enginePid()?.let { pid -> KeyValue("Процесс", "PID $pid") }
            if (configExists) KeyValue("Конфиг", "configs/_main.cfg") else {
                Text(
                    "Конфиг не создан — заполните его во вкладке «Настройки»",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error,
                )
            }

            error?.let {
                Spacer(Modifier.height(6.dp))
                Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            }

            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AccentButton(
                    if (engineAlive) "Перезапустить движок" else "Запустить движок",
                    enabled = !busy,
                    modifier = Modifier.weight(1f),
                ) { act(if (engineAlive) "restart" else "start") }
                GhostButton("Адрес", enabled = !busy) { showUrl = !showUrl }
            }

            if (showUrl) {
                Spacer(Modifier.height(8.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(
                        value = urlField,
                        onValueChange = { urlField = it },
                        modifier = Modifier.weight(1f),
                        singleLine = true,
                        label = { Text("URL сервера") },
                        placeholder = { Text("http://127.0.0.1:8765") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                    )
                    Spacer(Modifier.width(6.dp))
                    AccentButton("ОК", enabled = !busy) {
                        val normalized = urlField.trim().ifBlank { serverUrl }
                        if (normalized != serverUrl) {
                            api.setServer(normalized)
                            onServerUrlChange(normalized)
                        } else {
                            scope.launch { refresh() }
                        }
                    }
                }
            }
        }

        // ---------------------------------------------------------- //
        //  Бот
        // ---------------------------------------------------------- //
        CardSection(
            title = "Бот",
            trailing = {
                when {
                    running -> StatusPill("работает", OkGreen)
                    bot != null && bot.optBoolean("wanted") -> StatusPill("остановлен", ErrRed)
                    else -> StatusPill("не запущен", MaterialTheme.colorScheme.outline)
                }
            },
        ) {
            if (bot != null) {
                KeyValue("PID", bot.opt("pid")?.toString() ?: "—")
                KeyValue(
                    "Аптайм",
                    if (running) uptimeText(bot.optDouble("uptime", 0.0)) else "—",
                )
            }
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AccentButton("Запустить", enabled = !busy && !running, modifier = Modifier.weight(1f)) { act("start") }
                GhostButton("Стоп", enabled = !busy && running, modifier = Modifier.weight(1f)) { act("stop") }
                GhostButton("Рестарт", enabled = !busy && running, modifier = Modifier.weight(1f)) { act("restart") }
            }
        }

        // ---------------------------------------------------------- //
        //  Аккаунт FunPay
        // ---------------------------------------------------------- //
        val username = account?.optString("username").orEmpty()
        CardSection(
            title = "Аккаунт FunPay",
            subtitle = if (username.isBlank()) "Нужен для чатов и автовыдачи" else null,
            trailing = {
                when {
                    username.isNotBlank() -> StatusPill("подключён", OkGreen)
                    else -> StatusPill("не подключён", MaterialTheme.colorScheme.outline)
                }
            },
        ) {
            if (username.isNotBlank()) {
                KeyValue("Имя", username)
                account?.optLong("id", 0L)?.takeIf { it > 0 }?.let { KeyValue("ID", it.toString()) }
                if (account?.optBoolean("banned") == true) {
                    Spacer(Modifier.height(4.dp))
                    Text("Аккаунт заблокирован", color = MaterialTheme.colorScheme.error,
                        style = MaterialTheme.typography.bodySmall)
                }
            }
            Spacer(Modifier.height(8.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                AccentButton(
                    if (username.isBlank()) "Подключить" else "Переподключить",
                    enabled = !busy && configExists,
                    modifier = Modifier.weight(1f),
                ) {
                    scope.launch {
                        busy = true
                        error = null
                        try {
                            api.fpConnect()
                            api.configReload()
                            refresh()
                        } catch (e: Exception) {
                            error = e.message ?: "не удалось подключить"
                            busy = false
                        }
                    }
                }
                GhostButton("Обновить", enabled = !busy, modifier = Modifier.weight(1f)) {
                    scope.launch { refresh() }
                }
            }
        }

        // ---------------------------------------------------------- //
        //  Система
        // ---------------------------------------------------------- //
        val sysInfo = sys
        if (sysInfo != null && sysInfo.length() > 0) {
            CardSection(title = "Система") {
                sysInfo.optString("cpuText").takeIf { it.isNotBlank() }?.let { KeyValue("CPU", it) }
                sysInfo.optString("memText").takeIf { it.isNotBlank() }?.let { KeyValue("Память", it) }
                sysInfo.opt("cores")?.takeIf { !it.toString().isNullOrBlank() && it.toString() != "null" }
                    ?.let { KeyValue("Ядер", it.toString()) }
                sysInfo.optString("loadText").takeIf { it.isNotBlank() }?.let { KeyValue("Load", it) }
            }
        }

        Spacer(Modifier.height(4.dp))
        Text(
            "Cardinal Mobile · клиент FunPayCardinal",
            modifier = Modifier.padding(horizontal = 16.dp),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Spacer(Modifier.height(12.dp))
    }
}
