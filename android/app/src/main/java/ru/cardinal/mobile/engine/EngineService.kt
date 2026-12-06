package ru.cardinal.mobile.engine

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import ru.cardinal.mobile.MainActivity
import ru.cardinal.mobile.R

/**
 * Движок Кардинала: внутри этого процесса крутится Python — HTTP-сервер
 * приложения и бот. Живёт отдельным процессом `:engine`, поэтому
 * «Стоп» бота — это честное убийство процесса: умирают все потоки,
 * а сам интерфейс продолжает работать.
 *
 * Это foreground-сервис с постоянным уведомлением: пока вы не остановите
 * движок сами, Android не убьёт его при закрытии приложения.
 */
class EngineService : Service() {

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        startAsForeground()
    }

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

    // -------------------------------------------------------------- //
    //  Постоянное уведомление — держит процесс живым
    // -------------------------------------------------------------- //

    private fun startAsForeground() {
        val nm = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                CHANNEL_ID,
                "Движок Cardinal",
                NotificationManager.IMPORTANCE_LOW,   // без звука, но видно
            ).apply {
                description = "Сервер и бот Cardinal работают в фоне"
            }
            nm.createNotificationChannel(channel)
        }

        val openApp = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE,
        )

        val notification: Notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle("Cardinal работает")
            .setContentText("Сервер и бот живут в фоне — остановите во вкладке «Статус»")
            .setContentIntent(openApp)
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID, notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    companion object {
        private const val TAG = "CardinalEngine"
        private const val CHANNEL_ID = "cardinal_engine"
        private const val NOTIFICATION_ID = 47

        @Volatile
        private var started = false
    }
}
