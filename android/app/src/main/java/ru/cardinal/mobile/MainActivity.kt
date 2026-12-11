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
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import kotlinx.coroutines.launch
import java.io.File
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import ru.cardinal.mobile.engine.EngineController
import ru.cardinal.mobile.net.CardinalApi
import ru.cardinal.mobile.ui.AppSettingsScreen
import ru.cardinal.mobile.ui.CardinalTheme
import ru.cardinal.mobile.ui.ConfigScreen
import ru.cardinal.mobile.ui.LogsScreen
import ru.cardinal.mobile.ui.PluginsScreen
import ru.cardinal.mobile.ui.StatusScreen
import ru.cardinal.mobile.ui.TgScreen

private const val PREFS = "cardinal"
private const val KEY_SERVER = "server_url"
private const val DEFAULT_SERVER = "http://127.0.0.1:8765"

// Настройки самого приложения (живут в SharedPreferences, не в конфиге бота).
private const val KEY_THEME = "theme_mode"        // system | light | dark
private const val KEY_DYNAMIC = "dynamic_color"   // Material You
private const val KEY_AUTO_START = "auto_start_engine"
private const val KEY_BUILD_CODE = "last_version_code"

private const val THEME_SYSTEM = "system"

private enum class Tab(val title: String, val icon: ImageVector) {
    STATUS("Статус", Icons.Filled.Dashboard),
    CONFIG("Настройки", Icons.Filled.Tune),
    PLUGINS("Плагины", Icons.Filled.Extension),
    LOGS("Журнал", Icons.Filled.Terminal),
    TG("Telegram", Icons.AutoMirrored.Filled.Send),
}

class MainActivity : ComponentActivity() {

    private val notifPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            notifGranted = granted
        }

    // Тема и поведение приложения: меняются в «Настройки приложения»
    // и применяются сразу, без перезапуска.
    private var themeMode by mutableStateOf(THEME_SYSTEM)
    private var dynamicColor by mutableStateOf(false)
    private var autoStartEngine by mutableStateOf(true)
    private var notifGranted by mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val prefs = getSharedPreferences(PREFS, Context.MODE_PRIVATE)

        // Chaquopy распаковывает Python-код в files/chaquopy один раз и при
        // обновлении APK может оставить старый код — тогда новые эндпоинты
        // и плагины не появляются. Чистим распаковку только при смене версии.
        @Suppress("DEPRECATION")
        val code = packageManager.getPackageInfo(packageName, 0).versionCode
        if (prefs.getInt(KEY_BUILD_CODE, 0) != code) {
            runCatching { File(filesDir, "chaquopy").deleteRecursively() }
            prefs.edit().putInt(KEY_BUILD_CODE, code).apply()
        }

        val savedUrl = prefs.getString(KEY_SERVER, DEFAULT_SERVER) ?: DEFAULT_SERVER
        val api = CardinalApi(savedUrl)

        themeMode = prefs.getString(KEY_THEME, THEME_SYSTEM) ?: THEME_SYSTEM
        dynamicColor = prefs.getBoolean(KEY_DYNAMIC, false)
        autoStartEngine = prefs.getBoolean(KEY_AUTO_START, true)
        notifGranted = hasNotificationPermission()

        // Движок (Python-сервер + бот) поднимаем сразу: foreground-сервис
        // переживает закрытие приложения, пока вы сами его не остановите.
        // Отключается в настройках приложения.
        if (autoStartEngine) EngineController(this).ensureStarted()
        askNotificationPermission()

        setContent {
            CardinalTheme(
                darkTheme = when (themeMode) {
                    "light" -> false
                    "dark" -> true
                    else -> null
                },
                dynamicColor = dynamicColor,
            ) {
                AppShell(
                    api = api,
                    initialUrl = savedUrl,
                    onUrlChange = { url ->
                        prefs.edit().putString(KEY_SERVER, url).apply()
                    },
                    themeMode = themeMode,
                    onThemeModeChange = { mode ->
                        themeMode = mode
                        prefs.edit().putString(KEY_THEME, mode).apply()
                    },
                    dynamicColor = dynamicColor,
                    onDynamicColorChange = { on ->
                        dynamicColor = on
                        prefs.edit().putBoolean(KEY_DYNAMIC, on).apply()
                    },
                    autoStart = autoStartEngine,
                    onAutoStartChange = { on ->
                        autoStartEngine = on
                        prefs.edit().putBoolean(KEY_AUTO_START, on).apply()
                    },
                    notifGranted = notifGranted,
                    onRequestNotif = { askNotificationPermission() },
                )
            }
        }
    }

    private fun hasNotificationPermission(): Boolean =
        Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
                checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED

    private fun askNotificationPermission() {
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            notifPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        } else {
            notifGranted = hasNotificationPermission()
        }
    }
}

@Composable
private fun AppShell(
    api: CardinalApi,
    initialUrl: String,
    onUrlChange: (String) -> Unit,
    themeMode: String,
    onThemeModeChange: (String) -> Unit,
    dynamicColor: Boolean,
    onDynamicColorChange: (Boolean) -> Unit,
    autoStart: Boolean,
    onAutoStartChange: (Boolean) -> Unit,
    notifGranted: Boolean,
    onRequestNotif: () -> Unit,
) {
    var tab by remember { mutableStateOf(Tab.STATUS) }
    var serverUrl by remember { mutableStateOf(initialUrl) }
    // Настройки приложения — подшапочный экран над «Статусом», а не пункт
    // нижней навигации: это действие контекста, а не самостоятельный раздел.
    var showAppSettings by remember { mutableStateOf(false) }
    val context = androidx.compose.ui.platform.LocalContext.current
    val engine = remember { EngineController(context.applicationContext) }
    val scope = rememberCoroutineScope()
    // Настройки плагина и пароль ПУ применяются только при старте бота —
    // перезапускаем движок отсюда: из Python поток бота не убить.
    val restartEngine: () -> Unit = {
        scope.launch { engine.recycle(wanted = true) }
    }

    // Нижняя панель — плавающая «таблетка»: скруглённая, с тонкой рамкой и
    // отступом от краёв; системная полоса жестов остаётся под ней.
    val pillShape = RoundedCornerShape(28.dp)

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        bottomBar = {
            Box(
                Modifier
                    .fillMaxWidth()
                    .navigationBarsPadding()
                    .padding(horizontal = 14.dp, vertical = 8.dp)
                    .shadow(8.dp, pillShape, clip = true)
                    .background(MaterialTheme.colorScheme.surface, pillShape)
                    .border(1.dp, MaterialTheme.colorScheme.outlineVariant, pillShape),
            ) {
                NavigationBar(
                    modifier = Modifier.fillMaxWidth(),
                    containerColor = Color.Transparent,
                    contentColor = MaterialTheme.colorScheme.onSurface,
                    tonalElevation = 0.dp,
                    windowInsets = WindowInsets(0, 0, 0, 0),
                ) {
                    Tab.entries.forEach { item ->
                        NavigationBarItem(
                            selected = tab == item && !showAppSettings,
                            onClick = {
                                tab = item
                                showAppSettings = false
                            },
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
            }
        },
    ) { padding ->
        if (showAppSettings) {
            AppSettingsScreen(
                onBack = { showAppSettings = false },
                themeMode = themeMode,
                onThemeModeChange = onThemeModeChange,
                dynamicColor = dynamicColor,
                onDynamicColorChange = onDynamicColorChange,
                autoStart = autoStart,
                onAutoStartChange = onAutoStartChange,
                notifGranted = notifGranted,
                onRequestNotif = onRequestNotif,
                serverUrl = serverUrl,
                onServerUrlChange = { url ->
                    api.setServer(url)
                    serverUrl = url
                    onUrlChange(url)
                },
                modifier = Modifier.padding(padding),
            )
        } else {
            Crossfade(targetState = tab, modifier = Modifier.padding(padding)) { current ->
                when (current) {
                    Tab.STATUS -> StatusScreen(
                        api = api,
                        serverUrl = serverUrl,
                        onOpenSettings = { showAppSettings = true },
                        engine = engine,
                    )

                    Tab.CONFIG -> ConfigScreen(api)
                    Tab.PLUGINS -> PluginsScreen(api, onRestartEngine = restartEngine)
                    Tab.LOGS -> LogsScreen(api)
                    Tab.TG -> TgScreen(api, onRestartEngine = restartEngine)
                }
            }
        }
    }
}
