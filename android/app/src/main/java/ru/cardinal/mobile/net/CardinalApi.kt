package ru.cardinal.mobile.net

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/** Ошибка API: код HTTP, сообщение и — если сервер их прислал — ошибки по полям. */
class ApiException(
    val code: Int,
    message: String,
    val errors: List<FieldError> = emptyList(),
) : Exception(message)

data class FieldError(val section: String, val field: String, val message: String)

/**
 * Тонкий клиент к HTTP-серверу Кардинала (`app/server.py`).
 *
 * Только стандартные средства Android: HttpURLConnection + org.json.
 * Никаких лишних зависимостей — на телефоне каждый мегабайт на счету.
 */
class CardinalApi(serverUrl: String) {

    @Volatile
    private var baseUrl: String = serverUrl.trim().trimEnd('/')

    fun setServer(url: String) {
        baseUrl = url.trim().trimEnd('/')
    }

    fun server(): String = baseUrl

    // ------------------------------------------------------------------ //
    //  Транспорт
    // ------------------------------------------------------------------ //

    private fun open(method: String, path: String): HttpURLConnection {
        val conn = URL(baseUrl + path).openConnection() as HttpURLConnection
        conn.requestMethod = method
        conn.connectTimeout = 4_000
        conn.readTimeout = 20_000
        conn.setRequestProperty("Accept", "application/json")
        conn.setRequestProperty("User-Agent", "CardinalMobile/1.0")
        return conn
    }

    private suspend fun request(method: String, path: String, body: JSONObject? = null): JSONObject =
        withContext(Dispatchers.IO) {
            val conn = open(method, path)
            try {
                if (body != null) {
                    conn.doOutput = true
                    conn.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                    OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(body.toString()) }
                }
                readJson(conn)
            } finally {
                conn.disconnect()
            }
        }

    /** Читает ответ и превращает ошибку в [ApiException] с текстом поля. */
    private fun readJson(conn: HttpURLConnection): JSONObject {
        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else conn.errorStream
        val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() } ?: ""
        val json = if (text.isBlank()) JSONObject() else runCatching { JSONObject(text) }.getOrDefault(JSONObject())

        if (code !in 200..299) {
            val errors = json.optJSONArray("errors")?.let { parseErrors(it) } ?: emptyList()
            val message = json.optString("error").ifBlank { "HTTP $code" }
            throw ApiException(code, message, errors)
        }
        return json
    }

    private fun parseErrors(arr: JSONArray): List<FieldError> = buildList {
        for (i in 0 until arr.length()) {
            val e = arr.optJSONObject(i) ?: continue
            add(
                FieldError(
                    section = e.optString("section"),
                    field = e.optString("field"),
                    message = e.optString("message"),
                )
            )
        }
    }

    private suspend fun post(path: String): JSONObject = request("POST", path)

    // ------------------------------------------------------------------ //
    //  Эндпоинты
    // ------------------------------------------------------------------ //

    suspend fun status(): JSONObject = request("GET", "/api/status")

    suspend fun sysInfo(): JSONObject = request("GET", "/api/sys")

    suspend fun logs(since: Long = 0L): JSONObject = request("GET", "/api/logs?since=$since")

    suspend fun config(): JSONObject = request("GET", "/api/config")

    suspend fun configRaw(): String =
        withContext(Dispatchers.IO) {
            val conn = open("GET", "/api/config/raw")
            try {
                if (conn.responseCode !in 200..299) throw ApiException(conn.responseCode, "не удалось прочитать конфиг")
                conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            } finally {
                conn.disconnect()
            }
        }

    suspend fun saveConfig(values: JSONObject): JSONObject =
        request("PUT", "/api/config", JSONObject().put("values", values))

    suspend fun saveRaw(raw: String): JSONObject =
        request("PUT", "/api/config/raw", JSONObject().put("raw", raw))

    suspend fun bot(action: String): JSONObject = post("/api/bot/$action")

    suspend fun fpConnect(): JSONObject = post("/api/fp/connect")

    suspend fun configReload(): JSONObject = post("/api/config/reload")

    // ------------------------------------------------------------------ //
    //  Плагины
    // ------------------------------------------------------------------ //

    suspend fun plugins(): JSONObject = request("GET", "/api/plugins")

    /** Загрузка плагина: тело — байты файла .py, имя файла — в query. */
    suspend fun uploadPlugin(name: String, bytes: ByteArray): JSONObject =
        withContext(Dispatchers.IO) {
            val conn = open("POST", "/api/plugins/upload?name=" + URLEncoder.encode(name, "UTF-8"))
            try {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/octet-stream")
                conn.outputStream.use { it.write(bytes) }
                readJson(conn)
            } finally {
                conn.disconnect()
            }
        }

    /** Действие над плагином: toggle | pin | delete. */
    suspend fun pluginAction(action: String, uuid: String): JSONObject =
        request("POST", "/api/plugins/$action", JSONObject().put("uuid", uuid))

    /** Настройки плагина: файл, пары ключ-значение и сырой текст. */
    suspend fun pluginSettings(uuid: String): JSONObject =
        request("GET", "/api/plugins/settings?uuid=" + URLEncoder.encode(uuid, "UTF-8"))

    /** Сохранение настроек плагина: по полям или сырым текстом. */
    suspend fun savePluginSettings(
        uuid: String,
        values: JSONObject? = null,
        raw: String? = null,
    ): JSONObject {
        val payload = JSONObject().put("uuid", uuid)
        if (raw != null) payload.put("raw", raw)
        else payload.put("values", values ?: JSONObject())
        return request("PUT", "/api/plugins/settings", payload)
    }

    /** Сброс кулдауна и порога приветствий — чтобы проверить приветствие сразу. */
    suspend fun greetingsReset(): JSONObject = post("/api/greetings/reset")

    suspend fun chats(): JSONArray = request("GET", "/api/chats").getJSONArray("chats")

    suspend fun chat(id: Long): JSONObject = request("GET", "/api/chats/$id")

    suspend fun sendMessage(id: Long, text: String): JSONObject =
        request("POST", "/api/chats/$id/messages", JSONObject().put("text", text))

    // ------------------------------------------------------------------ //
    //  Telegram: чат с ботом внутри приложения
    // ------------------------------------------------------------------ //

    suspend fun tgInfo(): JSONObject = request("GET", "/api/tg")

    suspend fun tgMessages(since: Long = 0L): JSONObject =
        request("GET", "/api/tg/messages?since=$since")

    suspend fun tgSend(text: String): JSONObject =
        request("POST", "/api/tg/send", JSONObject().put("text", text))

    /** Статус секретного пароля входа в ПУ: задан ли и можно ли проверить. */
    suspend fun tgPasswordStatus(): JSONObject = request("GET", "/api/tg/password")

    /** Задать пароль; пустая строка — сбросить (вход по паролю закроется). */
    suspend fun setTgPassword(password: String): JSONObject =
        request("POST", "/api/tg/password", JSONObject().put("password", password))

    // ------------------------------------------------------------------ //
    //  SSE /api/events — статус бота и журнал вживую
    // ------------------------------------------------------------------ //

    /**
     * Открывает поток событий и возвращает функцию закрытия.
     * Колбэк вызывается на потоке чтения — публиковать в UI нужно через Handler.
     */
    fun stream(onEvent: (String, JSONArray) -> Unit, onStatus: (JSONObject) -> Unit, onEnd: () -> Unit): () -> Unit {
        val closed = java.util.concurrent.atomic.AtomicBoolean(false)
        var conn: HttpURLConnection? = null
        val thread = Thread {
            try {
                conn = open("GET", "/api/events")
                conn!!.readTimeout = 0
                val reader = BufferedReader(InputStreamReader(conn!!.inputStream, Charsets.UTF_8))
                var event = ""
                val data = StringBuilder()
                while (!closed.get()) {
                    val line = reader.readLine() ?: break
                    when {
                        line.startsWith("event:") -> event = line.substring(5).trim()
                        line.startsWith("data:") -> {
                            if (data.isNotEmpty()) data.append('\n')
                            data.append(line.substring(5).trim())
                        }
                        line.isEmpty() -> {
                            if (event.isNotEmpty() && data.isNotEmpty()) {
                                val payload = data.toString()
                                runCatching {
                                    when (event) {
                                        "status" -> onStatus(JSONObject(payload))
                                        "logs" -> onEvent("logs", JSONArray(payload))
                                    }
                                }
                            }
                            event = ""
                            data.setLength(0)
                        }
                    }
                }
                reader.close()
            } catch (_: Exception) {
                // обрыв соединения — молча, экран сам переподключится
            } finally {
                runCatching { conn?.disconnect() }
                if (!closed.get()) onEnd()
            }
        }.apply {
            isDaemon = true
            start()
        }

        return {
            closed.set(true)
            thread.interrupt()
            runCatching { conn?.disconnect() }
        }
    }
}
