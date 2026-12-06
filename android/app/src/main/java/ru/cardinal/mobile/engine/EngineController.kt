package ru.cardinal.mobile.engine

import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.os.Process
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/**
 * Управление процессом движка из интерфейса.
 *
 * Флаг «бот запущен» хранится в двух местах: в SharedPreferences (для UI)
 * и в файле `bot_wanted.flag` во внутреннем хранилище — его читает Python,
 * когда процесс стартует заново.
 */
class EngineController(private val context: Context) {

    private val prefs by lazy {
        context.getSharedPreferences("cardinal", Context.MODE_PRIVATE)
    }

    fun enginePid(): Int? {
        val am = context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val target = context.packageName + ":engine"
        return am.runningAppProcesses?.firstOrNull { it.processName == target }?.pid
    }

    fun isRunning(): Boolean = enginePid() != null

    fun botWanted(): Boolean = prefs.getBoolean(KEY_BOT_WANTED, false)

    private fun writeWanted(wanted: Boolean) {
        prefs.edit().putBoolean(KEY_BOT_WANTED, wanted).apply()
        runCatching {
            File(context.filesDir, FLAG_FILE).writeText(if (wanted) "1" else "0")
        }
    }

    /** Запоминает желаемое состояние бота (читает его Python при старте). */
    fun noteWanted(wanted: Boolean) = writeWanted(wanted)

    /** Поднимает движок, если он ещё не жив (бот — по сохранённому флагу). */
    fun ensureStarted() {
        if (isRunning()) return
        writeWanted(botWanted())
        startEngine()
    }

    /**
     * Запуск сервиса: на Android 8+ только через startForegroundService —
     * сервис сам поднимает постоянное уведомление и держит процесс живым.
     */
    private fun startEngine() {
        val intent = Intent(context, EngineService::class.java)
        runCatching {
            context.startForegroundService(intent)
        }.onFailure {
            // На старых прошивках/запретах фонового старта — обычный старт.
            runCatching { context.startService(intent) }
        }
    }

    /**
     * Честная остановка/перезапуск: убиваем процесс движка и поднимаем
     * его заново с новым флагом. Потоки бота умирают вместе с процессом.
     */
    suspend fun recycle(wanted: Boolean) = withContext(Dispatchers.IO) {
        writeWanted(wanted)
        enginePid()?.let { pid ->
            runCatching { Process.killProcess(pid) }
            // На всякий случай — через системный kill, если свой не сработал.
            Thread.sleep(200)
            if (enginePid() != null) {
                runCatching {
                    Runtime.getRuntime().exec(arrayOf("kill", "-9", pid.toString())).waitFor()
                }
            }
        }
        // Ждём, пока порт освободится, и только тогда поднимаем заново.
        var waited = 0
        while (enginePid() != null && waited < 4000) {
            Thread.sleep(100)
            waited += 100
        }
        Thread.sleep(300)
        startEngine()
    }

    companion object {
        private const val KEY_BOT_WANTED = "bot_wanted"
        private const val FLAG_FILE = "bot_wanted.flag"
    }
}
