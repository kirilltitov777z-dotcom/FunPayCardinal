package ru.cardinal.mobile.ui

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/*
 * Полная палитра Material 3: все роли (primary/secondary/tertiary, контейнеры,
 * outline, ошибка) в светлой и тёмной теме. Идентичность приложения — синяя:
 * светлая тема живёт на голубом фоне, тёмная — на глубоком тёмно-синем (нэйви),
 * акцент тот же, что у иконки (#0067C0). На Android 12+ по желанию сверху —
 * Material You. Формы — стандартные M3-скругления, шрифты — M3-типографика
 * с уплотнёнными заголовками.
 */

/** Семантические цвета приложения: их читают карточки, чипы и журнал. */
val OkGreen = Color(0xFF1E7A3C)
val ErrRed = Color(0xFFB3261E)
val WarnAmber = Color(0xFF8A5100)

/** Те же роли, но читаемые на тёмно-синем фоне. */
val OkGreenDark = Color(0xFF4ADE80)
val ErrRedDark = Color(0xFFFF8A85)
val WarnAmberDark = Color(0xFFFFC24D)

private val LightColors = lightColorScheme(
    primary = Color(0xFF0067C0),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFD6E7FF),
    onPrimaryContainer = Color(0xFF001E36),
    secondary = Color(0xFF4A6079),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFD7E3FF),
    onSecondaryContainer = Color(0xFF0D1C34),
    tertiary = Color(0xFF2E6370),
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFFC0E8FF),
    onTertiaryContainer = Color(0xFF001F2A),
    error = Color(0xFFB3261E),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFFDAD6),
    onErrorContainer = Color(0xFF410002),
    background = Color(0xFFEFF5FF),
    onBackground = Color(0xFF191C20),
    surface = Color(0xFFF8FAFF),
    onSurface = Color(0xFF191C20),
    surfaceVariant = Color(0xFFDFE4F0),
    onSurfaceVariant = Color(0xFF414754),
    outline = Color(0xFF717789),
    outlineVariant = Color(0xFFC1C7D8),
)

private val DarkColors = darkColorScheme(
    primary = Color(0xFF8FC2FF),
    onPrimary = Color(0xFF00315C),
    primaryContainer = Color(0xFF00497E),
    onPrimaryContainer = Color(0xFFD6E7FF),
    secondary = Color(0xFFBBC7E0),
    onSecondary = Color(0xFF22314C),
    secondaryContainer = Color(0xFF2A3C5C),
    onSecondaryContainer = Color(0xFFD7E3FF),
    tertiary = Color(0xFF9FD1E8),
    onTertiary = Color(0xFF003548),
    tertiaryContainer = Color(0xFF204B5E),
    onTertiaryContainer = Color(0xFFC6E9FF),
    error = Color(0xFFFFB4AB),
    onError = Color(0xFF690005),
    errorContainer = Color(0xFF93000A),
    onErrorContainer = Color(0xFFFFDAD6),
    // Глубокий тёмно-синий: фон — самый низкий слой, поверхность чуть светлее.
    background = Color(0xFF0A1526),
    onBackground = Color(0xFFDEE3EC),
    surface = Color(0xFF101F36),
    onSurface = Color(0xFFDEE3EC),
    surfaceVariant = Color(0xFF1B2E4A),
    onSurfaceVariant = Color(0xFFB4BDCE),
    outline = Color(0xFF7D8798),
    outlineVariant = Color(0xFF3A4A66),
)

// Формы Material 3: от мелких чипов до больших карточек-секций.
private val AppShapes = Shapes(
    extraSmall = RoundedCornerShape(4.dp),
    small = RoundedCornerShape(8.dp),
    medium = RoundedCornerShape(12.dp),
    large = RoundedCornerShape(16.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

private val baseTypography = Typography()

// M3-типографика с компактными заголовками: экраны телефонные, воздух
// отдаётся содержимому, а не шапкам.
private val AppTypography = Typography(
    headlineSmall = baseTypography.headlineSmall.copy(fontWeight = FontWeight.SemiBold),
    titleLarge = baseTypography.titleLarge.copy(fontWeight = FontWeight.SemiBold, fontSize = 20.sp),
    titleMedium = baseTypography.titleMedium.copy(fontWeight = FontWeight.SemiBold, fontSize = 15.sp),
    titleSmall = baseTypography.titleSmall.copy(fontWeight = FontWeight.Medium),
    bodyMedium = baseTypography.bodyMedium.copy(fontSize = 14.sp, lineHeight = 19.sp),
    bodySmall = baseTypography.bodySmall.copy(fontSize = 12.sp, lineHeight = 16.sp),
    labelLarge = baseTypography.labelLarge.copy(fontWeight = FontWeight.Medium),
    labelMedium = baseTypography.labelMedium.copy(fontWeight = FontWeight.Medium, fontSize = 13.sp),
    labelSmall = baseTypography.labelSmall.copy(fontWeight = FontWeight.Medium, fontSize = 11.sp),
)

/**
 * Тема приложения.
 *
 * @param darkTheme `null` — следуем за системой, `true`/`false` — принудительная
 *                  тема, выбранная во вкладке «Настройки приложения».
 * @param dynamicColor Material You (палитра из обоев) — только Android 12+.
 */
@Composable
fun CardinalTheme(
    darkTheme: Boolean? = null,
    dynamicColor: Boolean = false,
    content: @Composable () -> Unit,
) {
    val systemDark = isSystemInDarkTheme()
    val dark = darkTheme ?: systemDark
    val context = LocalContext.current
    // Material You — по желанию: на Android 12+ палитра берётся из обоев,
    // иначе (и ниже 12) работает синяя палитра приложения выше.
    val colors = when {
        dynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
            if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)

        dark -> DarkColors
        else -> LightColors
    }
    MaterialTheme(
        colorScheme = colors,
        typography = AppTypography,
        shapes = AppShapes,
        content = content,
    )
}

/**
 * Насколько тёмный активный фон. Считаем по самой палитре, а не по
 * `isSystemInDarkTheme()`: тему можно принудительно переключить в настройках,
 * и тогда системный признак врёт.
 */
@Composable
fun isDarkBackground(): Boolean = MaterialTheme.colorScheme.background.luminance() < 0.5f

// Смысловые цвета статусов, контрастные для активной темы: те жёлтые/зелёные
// значения на светлом фоне не дотягивают до 4.5:1, а на тёмно-синем — наоборот
// слишком тёмные. Вызывающие стороны берут их отсюда, а не хардкодят.
@Composable
fun statusOk(): Color = if (isDarkBackground()) OkGreenDark else OkGreen

@Composable
fun statusErr(): Color = if (isDarkBackground()) ErrRedDark else ErrRed

@Composable
fun statusWarn(): Color = if (isDarkBackground()) WarnAmberDark else WarnAmber
