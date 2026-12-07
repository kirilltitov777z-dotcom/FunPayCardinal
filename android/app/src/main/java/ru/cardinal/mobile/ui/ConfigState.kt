package ru.cardinal.mobile.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONObject
import ru.cardinal.mobile.net.CardinalApi

/** Разобранная схема конфига: секции и их поля в порядке из сервера. */
data class FieldSpec(
    val name: String,
    val type: String,
    val label: String,
    val hint: String?,
    val options: List<Pair<String, String>>,
)

data class SectionSpec(
    val key: String,
    val title: String,
    val desc: String?,
    val fields: List<FieldSpec>,
)

fun parseSchema(raw: JSONObject): List<SectionSpec> {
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

/**
 * Рабочее состояние конфига на уровне процесса.
 *
 * Раньше состояние жило в `remember` внутри экрана: уход на другую вкладку
 * уничтожал комозицию, возврат перечитывал конфиг с сервера — и всё, что
 * переключили, но не сохранили, слетало (баг с «авто-подниманием»).
 * Теперь значения переживают переходы, а тумблеры сохраняются сразу.
 */
object ConfigState {
    var sections by mutableStateOf<List<SectionSpec>>(emptyList())
    var values by mutableStateOf<Map<String, Map<String, String>>>(emptyMap())
    var loaded by mutableStateOf(false)
    var loading by mutableStateOf(false)
    var exists by mutableStateOf(false)
    var message by mutableStateOf<String?>(null)
    var fieldErrors by mutableStateOf<List<Pair<String, String>>>(emptyList()) // "section.field" -> текст

    /** Последнее успешное «Сохранено» — чтобы мигнуть подтверждением. */
    var savedAt by mutableStateOf(0L)

    fun edit(section: String, field: String, v: String) {
        val cur = values.toMutableMap()
        val row = (cur[section] ?: emptyMap()).toMutableMap()
        row[field] = v
        cur[section] = row
        values = cur
    }

    fun reset() {
        sections = emptyList()
        values = emptyMap()
        loaded = false
        loading = false
        message = null
        fieldErrors = emptyList()
    }

    suspend fun load(api: CardinalApi) {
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
            loaded = true
            message = null
            fieldErrors = emptyList()
        } catch (e: Exception) {
            message = e.message ?: "не удалось прочитать конфиг"
        }
        loading = false
    }

    /**
     * Пишет одно поле на сервер сразу (сервер принимает частичные значения —
     * остальные ключи не трогает). Переключатель не должен слетать при
     * уходе с экрана.
     */
    suspend fun saveField(api: CardinalApi, section: String, field: String, value: String) {
        edit(section, field, value)
        val payload = JSONObject().put(section, JSONObject().put(field, value))
        try {
            val res = api.saveConfig(payload)
            fieldErrors = fieldErrors.filterNot { it.first == "$section.$field" }
            savedAt = System.currentTimeMillis()
            restartNote(res)?.let { message = it }
        } catch (e: Exception) {
            message = e.message ?: "не удалось сохранить $field"
        }
    }

    /**
     * Сервер применяет конфиг к живому боту сразу, но часть настроек
     * (аккаунт, прокси, Telegram) физически пересобирается только при
     * старте — тогда об этом надо сказать, а не молчать.
     */
    private fun restartNote(res: JSONObject): String? {
        val restart = res.optJSONObject("reload")?.optJSONArray("restart") ?: return null
        if (restart.length() == 0) return null
        val items = buildList { for (i in 0 until restart.length()) add(restart.optString(i)) }
        return "Сохранено; бот перезапустите — не подхватилось: ${items.joinToString(", ")}"
    }

    /** Сохранение всех изменённых текстовых полей (кнопка «Сохранить»). */
    suspend fun saveAll(api: CardinalApi): Boolean {
        val payload = JSONObject()
        for ((sec, row) in values) {
            val obj = JSONObject()
            for ((f, v) in row) obj.put(f, v)
            payload.put(sec, obj)
        }
        return try {
            val res = api.saveConfig(payload)
            api.configReload()
            fieldErrors = emptyList()
            message = restartNote(res) ?: "Конфиг сохранён"
            savedAt = System.currentTimeMillis()
            true
        } catch (e: ru.cardinal.mobile.net.ApiException) {
            fieldErrors = e.errors.map { "${it.section}.${it.field}" to it.message }
            message = e.message
            false
        } catch (e: Exception) {
            message = e.message ?: "не удалось сохранить"
            false
        }
    }
}
