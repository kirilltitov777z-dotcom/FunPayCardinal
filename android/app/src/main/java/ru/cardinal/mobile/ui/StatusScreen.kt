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
import androidx.compose.ui.text.font.FontWeight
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
 * Главный экран: герой-блок с общей картиной системы, плитки трёх опор
 * (движок, бот, аккаунт) и карточки с управлением. Ошибка показывается
 * внутри карточки, которая её и вызвала — её видно сразу, а не где-то выше.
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
    var engineError by remember { mutableStateOf<String?>(null) }
    var botError by remember { mutableStateOf<String?>(null) }
    var fpError by remember { mutableStateOf<String?>(null) }
    var connecting by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var urlField by remember { mutableStateOf(serverUrl) }
    var showUrl by remember { mutableStateOf(false) }

    suspend fun refresh(silent: Boolean = false) {
        if (!silent) busy = true
        engineError = null
        try {
            status = api.status()
            sys = runCatching { api.sysInfo() }.getOrNull()
        } catch (e: Exception) {
            engineError = e.message ?: "сервер не отвечает"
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

    /** Общая логика действий; [onError] получает текст ошибки в свою карточку. */
    fun act(name: String, onError: (String?) -> Unit) {
        scope.launch {
            busy = true
            onError(null)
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
                onError(e.message ?: "ошибка")
                busy = false
            }
        }
    }

    fun connect() {
        scope.launch {
            busy = true
            connecting = true
            fpError = null
            try {
                api.fpConnect()
                api.configReload()
                refresh()
            } catch (e: Exception) {
                fpError = e.message ?: "не удалось подключить"
                busy = false
            }
            connecting = false
        }
    }

    val bot = status?.optJSONObject("bot")
    val account = status?.optJSONObject("account")
    val configExists = status?.optBoolean("configExists") ?: false
    val running = bot?.optBoolean("running") ?: false
    val engineAlive = engine.isRunning()
    val username = account?.optString("username").orEmpty()

    val headline = when {
        engineAlive && running -> "Бот работает"
        engineAlive -> "Движок жив"
        else -> "Движок не запущен"
    }
    val heroColor = when {
        engineError != null && !engineAlive -> ErrRed
        engineAlive && running -> OkGreen
        engineAlive -> WarnAmber
        else -> MaterialTheme.colorScheme.outline
    }

    Column(Modifier.fillMaxSize()) {
        AppTopBar(
            title = "Кардинал",
            subtitle = serverUrl,
        )

        Column(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
        ) {
            // ---------------------------------------------------------- //
            //  Герой: общая картина + три опоры
            // ---------------------------------------------------------- //
            HeroCard(
                headline = headline,
                caption = when {
                    engineAlive && running -> "Движок и бот подняты, всё в фоне"
                    engineAlive -> "Сервер отвечает, бот ждёт запуска"
                    else -> "Откройте приложение — движок поднимется сам"
                },
                pill = { StatusPill(if (engineAlive) "онлайн" else "оффлайн", heroColor) },
            ) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    StatTile(
                        label = "Движок",
                        value = if (engineAlive) "жив" else "стоп",
                        tint = if (engineAlive) OkGreen else ErrRed,
                        modifier = Modifier.weight(1f),
                    )
                    StatTile(
                        label = "Бот",
                        value = when {
                            running -> "работает"
                            bot != null && bot.optBoolean("wanted") -> "стоп"
                            else -> "нет"
                        },
                        tint = when {
                            running -> OkGreen
                            bot != null && bot.optBoolean("wanted") -> ErrRed
                            else -> MaterialTheme.colorScheme.onSurfaceVariant
                        },
                        modifier = Modifier.weight(1f),
                    )
                    StatTile(
                        label = "FunPay",
                        value = if (username.isNotBlank()) "вход" else "нет",
                        tint = if (username.isNotBlank()) OkGreen
                        else MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.weight(1f),
                    )
                }

                Spacer(Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AccentButton(
                        if (engineAlive) "Перезапустить движок" else "Запустить движок",
                        enabled = !busy,
                        modifier = Modifier.weight(1f),
                    ) { act(if (engineAlive) "restart" else "start") { engineError = it } }
                    GhostButton("Адрес", enabled = !busy) { showUrl = !showUrl }
                }

                if (showUrl) {
                    Spacer(Modifier.height(10.dp))
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        OutlinedTextField(
                            value = urlField,
                            onValueChange = { urlField = it },
                            modifier = Modifier.weight(1f),
                            singleLine = true,
                            label = { Text("URL сервера") },
                            placeholder = { Text("http://127.0.0.1:8765") },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                        )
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
            //  Движок + сервер
            // ---------------------------------------------------------- //
            CardSection(
                title = "Движок",
                subtitle = if (engineAlive) "Работает в фоне — не закрывается с приложением"
                else "Не запущен — откройте приложение",
                trailing = {
                    when {
                        engineError != null && !engineAlive -> StatusPill("нет связи", ErrRed)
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

                engineError?.let {
                    Spacer(Modifier.height(6.dp))
                    Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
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
                botError?.let {
                    Spacer(Modifier.height(6.dp))
                    Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                }
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AccentButton("Запустить", enabled = !busy && !running, modifier = Modifier.weight(1f)) {
                        act("start") { botError = it }
                    }
                    GhostButton("Стоп", enabled = !busy && running, modifier = Modifier.weight(1f)) {
                        act("stop") { botError = it }
                    }
                    GhostButton("Рестарт", enabled = !busy && running, modifier = Modifier.weight(1f)) {
                        act("restart") { botError = it }
                    }
                }
            }

            // ---------------------------------------------------------- //
            //  Аккаунт FunPay
            // ---------------------------------------------------------- //
            CardSection(
                title = "Аккаунт FunPay",
                subtitle = when {
                    username.isNotBlank() -> null
                    configExists -> "Нужен для чатов и автовыдачи"
                    else -> "Сначала сохраните конфиг во вкладке «Настройки»"
                },
                trailing = {
                    when {
                        connecting -> StatusPill("подключаю…", WarnAmber)
                        username.isNotBlank() -> StatusPill("подключён", OkGreen)
                        else -> StatusPill("не подключён", MaterialTheme.colorScheme.outline)
                    }
                },
            ) {
                if (username.isNotBlank()) {
                    KeyValue("Имя", username)
                    account?.optLong("id", 0L)?.takeIf { it > 0 }?.let { KeyValue("ID", it.toString()) }
                    if (account?.optBoolean("fromBot") == true) KeyValue("Источник", "живой бот")
                    if (account?.optBoolean("banned") == true) {
                        Spacer(Modifier.height(4.dp))
                        Text(
                            "Аккаунт заблокирован",
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }

                fpError?.let {
                    Spacer(Modifier.height(6.dp))
                    Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
                }

                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    AccentButton(
                        when {
                            connecting -> "Подключаю…"
                            username.isBlank() -> "Подключить"
                            else -> "Переподключить"
                        },
                        enabled = !busy && !connecting && configExists,
                        modifier = Modifier.weight(1f),
                    ) { connect() }
                    GhostButton("Обновить", enabled = !busy, modifier = Modifier.weight(1f)) {
                        scope.launch { refresh() }
                    }
                }
            }

            // ---------------------------------------------------------- //
            //  Система — плитками, а не списком
            // ---------------------------------------------------------- //
            val sysInfo = sys
            if (sysInfo != null && sysInfo.length() > 0) {
                val cpu = sysInfo.optString("cpuText").takeIf { it.isNotBlank() }
                val mem = sysInfo.optString("memText").takeIf { it.isNotBlank() }
                val cores = sysInfo.opt("cores")?.takeIf {
                    !it.toString().isNullOrBlank() && it.toString() != "null"
                }
                val load = sysInfo.optString("loadText").takeIf { it.isNotBlank() }

                CardSection(title = "Система") {
                    if (cpu != null || mem != null) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            cpu?.let { StatTile("CPU", it, modifier = Modifier.weight(1f)) }
                            mem?.let { StatTile("Память", it, modifier = Modifier.weight(1f)) }
                        }
                        Spacer(Modifier.height(4.dp))
                    }
                    cores?.let { KeyValue("Ядер", it.toString()) }
                    load?.let { KeyValue("Load", it) }
                }
            }

            Spacer(Modifier.height(4.dp))
            Text(
                "Cardinal Mobile · клиент FunPayCardinal",
                modifier = Modifier.padding(horizontal = 18.dp),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(14.dp))
        }
    }
}
