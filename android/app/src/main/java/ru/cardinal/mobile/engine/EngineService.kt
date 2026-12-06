package ru.cardinal.mobile.engine

import android.app.Service
import android.content.Intent
import android.os.IBinder
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

/**
 * Движок Кардинала: внутри этого процесса крутится Python — HTTP-сервер
 * приложения и бот. Живёт отдельным процессом `:engine`, поэтому
 * «Стоп» бота — это честное убийство процесса: умирают все потоки,
 * а сам интерфейс продолжает работать.
 */
class EngineService : Service() {

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Повторный старт в живом процессе не должен поднять второй движок.
        if (started) return START_STICKY
        started = true

        Thread {
            try {
                if (!Python.isStarted()) {
                    Python.start(AndroidPlatform(this@EngineService))
                }
                Python.getInstance()
                    .getModule("app.mobile")
                    .callAttr("main")
            } catch (t: Throwable) {
                Log.e(TAG, "движок упал", t)
            }
            // Движок завершился — убиваем процесс, чтобы статус «жив/мёртв»
            // всегда совпадал с реальностью (сервер отвечает ⇔ процесс жив).
            android.os.Process.killProcess(android.os.Process.myPid())
        }.apply {
            isDaemon = true
            start()
        }
        return START_STICKY
    }

    companion object {
        private const val TAG = "CardinalEngine"

        @Volatile
        private var started = false
    }
}
