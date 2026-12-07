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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/*
 * Полная палитра Material 3: все роли (primary/secondary/tertiary, контейнеры,
 * outline, ошибка) в светлой и тёмной теме. На Android 12+ сверху — Material You
 * (динамические цвета из обоев), ниже — эта палитра. Формы — стандартные
 * M3-скругления, шрифты — M3-типографика с уплотнёнными заголовками.
 */

/** Семантические цвета приложения: их читают карточки, чипы и журнал. */
val OkGreen = Color(0xFF2E9E4F)
val ErrRed = Color(0xFFE5484D)
val WarnAmber = Color(0xFFB26A00)

private val LightColors = lightColorScheme(
    primary = Color(0xFF0061A4),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFD1E4FF),
    onPrimaryContainer = Color(0xFF001D36),
    secondary = Color(0xFF545F71),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFD8E3F8),
    onSecondaryContainer = Color(0xFF111C2B),
    tertiary = Color(0xFF6D5774),
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFFF4D9FF),
    onTertiaryContainer = Color(0xFF261430),
    error = Color(0xFFBA1A1A),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFFDAD6),
    onErrorContainer = Color(0xFF410002),
    background = Color(0xFFFDFCFF),
    onBackground = Color(0xFF1A1C1E),
    surface = Color(0xFFFDFCFF),
    onSurface = Color(0xFF1A1C1E),
    surfaceVariant = Color(0xFFDFE2EB),
    onSurfaceVariant = Color(0xFF43474E),
    outline = Color(0xFF73777F),
    outlineVariant = Color(0xFFC3C7CF),
)

private val DarkColors = darkColorScheme(
    primary = Color(0xFFA0CBFF),
    onPrimary = Color(0xFF003355),
    primaryContainer = Color(0xFF004A7C),
    onPrimaryContainer = Color(0xFFD1E4FF),
    secondary = Color(0xFFBCC7DB),
    onSecondary = Color(0xFF263141),
    secondaryContainer = Color(0xFF3D4858),
    onSecondaryContainer = Color(0xFFD8E3F8),
    tertiary = Color(0xFFD8BDE3),
    onTertiary = Color(0xFF3B2944),
    tertiaryContainer = Color(0xFF533F5B),
    onTertiaryContainer = Color(0xFFF4D9FF),
    error = Color(0xFFFFB4AB),
    onError = Color(0xFF690005),
    errorContainer = Color(0xFF93000A),
    onErrorContainer = Color(0xFFFFDAD6),
    background = Color(0xFF1A1C1E),
    onBackground = Color(0xFFE2E1E6),
    surface = Color(0xFF121418),
    onSurface = Color(0xFFE2E1E6),
    surfaceVariant = Color(0xFF43474E),
    onSurfaceVariant = Color(0xFFC3C7CF),
    outline = Color(0xFF8D9199),
    outlineVariant = Color(0xFF43474E),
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

@Composable
fun CardinalTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val context = LocalContext.current
    // Material You: на Android 12+ палитра берётся из обоев пользователя,
    // ниже — палитра приложения выше.
    val colors = when {
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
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
