package ru.cardinal.mobile.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/*
 * Полный редизайн «Кардинала»: собственная палитра вместо дефолтного
 * синего Material и вместо Material You (динамические цвета ломают бренд —
 * красный Кардинала обязан быть красным, что бы ни стояло в обоях).
 *
 * Тёмная тема — основная: почти чёрный фон, графитовые поверхности,
 * киноварный акцент. Светлая — тёплая бумага с тем же акцентом.
 * Формы и типографика пересобраны под карточный интерфейс с крупными
 * заголовками и плотными подписями.
 */

/** Семантические цвета: их читают карточки, чипы и журнал. */
val OkGreen = Color(0xFF3DDC84)
val ErrRed = Color(0xFFFF4D5A)
val WarnAmber = Color(0xFFFFB020)

/** Фирменный градиент: кнопки, герой-карточка, индикатор навигации. */
val AccentHot = Color(0xFFFF3D57)
val AccentDeep = Color(0xFFB0142A)

/** Мягкий ореол под акцентными поверхностями. */
val AccentGlow = Color(0x33FF3D57)

private val DarkColors = darkColorScheme(
    primary = Color(0xFFFF4D5A),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFF3A0E15),
    onPrimaryContainer = Color(0xFFFFD9DE),
    secondary = Color(0xFFFFB020),
    onSecondary = Color(0xFF2A1900),
    secondaryContainer = Color(0xFF3C2A05),
    onSecondaryContainer = Color(0xFFFFE6B3),
    tertiary = Color(0xFF6BD9C6),
    onTertiary = Color(0xFF04231D),
    tertiaryContainer = Color(0xFF113B34),
    onTertiaryContainer = Color(0xFFC9F5EC),
    error = Color(0xFFFF6B6B),
    onError = Color(0xFF3B0006),
    errorContainer = Color(0xFF4A1116),
    onErrorContainer = Color(0xFFFFDAD6),
    background = Color(0xFF09090D),
    onBackground = Color(0xFFE9E7EA),
    surface = Color(0xFF14141A),
    onSurface = Color(0xFFE9E7EA),
    surfaceVariant = Color(0xFF1D1D25),
    onSurfaceVariant = Color(0xFFA7A4AE),
    outline = Color(0xFF4C4956),
    outlineVariant = Color(0xFF28272F),
)

private val LightColors = lightColorScheme(
    primary = Color(0xFFC4162B),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFFFDFE3),
    onPrimaryContainer = Color(0xFF400008),
    secondary = Color(0xFF9A6200),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFFFDFB4),
    onSecondaryContainer = Color(0xFF321B00),
    tertiary = Color(0xFF00695C),
    onTertiary = Color(0xFFFFFFFF),
    tertiaryContainer = Color(0xFF9EF2E0),
    onTertiaryContainer = Color(0xFF00201A),
    error = Color(0xFFBA1A1A),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFFDAD6),
    onErrorContainer = Color(0xFF410002),
    background = Color(0xFFF6F3F3),
    onBackground = Color(0xFF1B1B1F),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF1B1B1F),
    surfaceVariant = Color(0xFFF0EBEC),
    onSurfaceVariant = Color(0xFF53515A),
    outline = Color(0xFF868089),
    outlineVariant = Color(0xFFDED7D9),
)

// Формы: скруглённее и теплее стандартных M3 — карточки почти на 20dp,
// контролы на 14dp, пилюли — полные.
private val AppShapes = Shapes(
    extraSmall = RoundedCornerShape(6.dp),
    small = RoundedCornerShape(10.dp),
    medium = RoundedCornerShape(14.dp),
    large = RoundedCornerShape(20.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

private val baseTypography = Typography()

// Крупные жирные заголовки, плотные подписи: экран телефонный, воздух
// уходит содержимому, а не шапкам.
private val AppTypography = Typography(
    headlineSmall = baseTypography.headlineSmall.copy(
        fontWeight = FontWeight.Bold,
        fontSize = 26.sp,
        letterSpacing = (-0.4).sp,
    ),
    headlineMedium = baseTypography.headlineMedium.copy(
        fontWeight = FontWeight.Bold,
        letterSpacing = (-0.5).sp,
    ),
    titleLarge = baseTypography.titleLarge.copy(
        fontWeight = FontWeight.Bold,
        fontSize = 21.sp,
        letterSpacing = (-0.2).sp,
    ),
    titleMedium = baseTypography.titleMedium.copy(fontWeight = FontWeight.SemiBold, fontSize = 15.sp),
    titleSmall = baseTypography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
    bodyMedium = baseTypography.bodyMedium.copy(fontSize = 14.sp, lineHeight = 19.sp),
    bodySmall = baseTypography.bodySmall.copy(fontSize = 12.sp, lineHeight = 16.sp),
    labelLarge = baseTypography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
    labelMedium = baseTypography.labelMedium.copy(fontWeight = FontWeight.SemiBold, fontSize = 13.sp),
    labelSmall = baseTypography.labelSmall.copy(
        fontWeight = FontWeight.SemiBold,
        fontSize = 11.sp,
        letterSpacing = 0.4.sp,
    ),
)

@Composable
fun CardinalTheme(content: @Composable () -> Unit) {
    // Своя палитра в обеих темах: динамические цвета отключены намеренно.
    val colors = if (isSystemInDarkTheme()) DarkColors else LightColors
    MaterialTheme(
        colorScheme = colors,
        typography = AppTypography,
        shapes = AppShapes,
        content = content,
    )
}
