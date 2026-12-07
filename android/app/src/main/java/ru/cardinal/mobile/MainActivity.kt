package ru.cardinal.mobile

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.Crossfade
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.Extension
import androidx.compose.material.icons.filled.Terminal
import androidx.compose.material.icons.filled.Tune
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import ru.cardinal.mobile.engine.EngineController
import ru.cardinal.mobile.net.CardinalApi
import ru.cardinal.mobile.ui.CardinalTheme
import ru.cardinal.mobile.ui.ConfigScreen
import ru.cardinal.mobile.ui.LogsScreen
import ru.cardinal.mobile.ui.PluginsScreen
import ru.cardinal.mobile.ui.StatusScreen
import ru.cardinal.mobile.ui.TgScreen

private const val PREFS = "cardinal"
private const val KEY_SERVER = "server_url"
private const val DEFAULT_SERVER = "http://127.0.0.1:8765"

private enum class Tab(val title: String, val icon: ImageVector) {
    STATUS("Статус", Icons.Filled.Dashboard),
    CONFIG("Настройки", Icons.Filled.Tune),
    PLUGINS("Плагины", Icons.Filled.Extension),
    LOGS("Журнал", Icons.Filled.Terminal),
    TG("Telegram", Icons.AutoMirrored.Filled.Send),
}

class MainActivity : ComponentActivity() {

    private val notifPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { /* без уведомлений тоже работаем */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val savedUrl = prefs.getString(KEY_SERVER, DEFAULT_SERVER) ?: DEFAULT_SERVER
        val api = CardinalApi(savedUrl)
        // Движок (Python-сервер + бот) поднимаем сразу: foreground-сервис
        // переживает закрытие приложения, пока вы сами его не остановите.
        EngineController(this).ensureStarted()
        askNotificationPermission()

        setContent {
            CardinalTheme {
                AppShell(
                    api = api,
                    initialUrl = savedUrl,
                    onUrlChange = { url ->
                        prefs.edit().putString(KEY_SERVER, url).apply()
                    },
                )
            }
        }
    }

    private fun askNotificationPermission() {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            notifPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }
}

@Composable
private fun AppShell(
    api: CardinalApi,
    initialUrl: String,
    onUrlChange: (String) -> Unit,
) {
    var tab by remember { mutableStateOf(Tab.STATUS) }
    var serverUrl by remember { mutableStateOf(initialUrl) }
    val context = androidx.compose.ui.platform.LocalContext.current
    val engine = remember { EngineController(context.applicationContext) }

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        bottomBar = {
            NavigationBar(
                containerColor = MaterialTheme.colorScheme.surface,
                tonalElevation = 6.dp,
            ) {
                Tab.entries.forEach { item ->
                    NavigationBarItem(
                        selected = tab == item,
                        onClick = { tab = item },
                        icon = { Icon(item.icon, contentDescription = item.title) },
                        label = { Text(item.title, style = MaterialTheme.typography.labelSmall) },
                        alwaysShowLabel = true,
                        colors = NavigationBarItemDefaults.colors(
                            indicatorColor = MaterialTheme.colorScheme.secondaryContainer,
                            selectedIconColor = MaterialTheme.colorScheme.onSecondaryContainer,
                            selectedTextColor = MaterialTheme.colorScheme.onSurface,
                            unselectedIconColor = MaterialTheme.colorScheme.onSurfaceVariant,
                            unselectedTextColor = MaterialTheme.colorScheme.onSurfaceVariant,
                        ),
                    )
                }
            }
        },
    ) { padding ->
        Crossfade(targetState = tab, modifier = Modifier.padding(padding)) { current ->
            when (current) {
                Tab.STATUS -> StatusScreen(
                    api = api,
                    serverUrl = serverUrl,
                    onServerUrlChange = { url ->
                        api.setServer(url)
                        serverUrl = url
                        onUrlChange(url)
                    },
                    engine = engine,
                )

                Tab.CONFIG -> ConfigScreen(api)
                Tab.PLUGINS -> PluginsScreen(api)
                Tab.LOGS -> LogsScreen(api)
                Tab.TG -> TgScreen(api)
            }
        }
    }
}
