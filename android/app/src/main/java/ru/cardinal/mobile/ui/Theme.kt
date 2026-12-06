package ru.cardinal.mobile.ui

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/*
 * Стиль Fluent: акцент Windows Blue, светлый фон #F3F3F3, тёмный #202020,
 * карточки с мягкой тенью и скруглением 12 — микс Fluent-палитры
 * и Material 3 компоновки.
 */

val FluentAccent = Color(0xFF0067C0)
val FluentAccentDark = Color(0xFF60CDFF)
val FluentBgLight = Color(0xFFF3F3F3)
val FluentBgDark = Color(0xFF202020)
val FluentCardDark = Color(0xFF2B2B2B)
val OkGreen = Color(0xFF0F7B0F)
val ErrRed = Color(0xFFC42B1C)

private val LightColors = lightColorScheme(
    primary = FluentAccent,
    onPrimary = Color.White,
    primaryContainer = Color(0xFFD6E3FF),
    onPrimaryContainer = Color(0xFF001C3A),
    secondary = Color(0xFF505A64),
    background = FluentBgLight,
    onBackground = Color(0xFF1A1C1E),
    surface = Color(0xFFFAFAFA),
    onSurface = Color(0xFF1A1C1E),
    surfaceVariant = Color(0xFFE7E2E6),
    onSurfaceVariant = Color(0xFF44474B),
    outline = Color(0xFF74777C),
    error = ErrRed,
)

private val DarkColors = darkColorScheme(
    primary = FluentAccentDark,
    onPrimary = Color(0xFF00314F),
    primaryContainer = Color(0xFF00497D),
    onPrimaryContainer = Color(0xFFD6E3FF),
    secondary = Color(0xFFBEC8D1),
    background = FluentBgDark,
    onBackground = Color(0xFFE2E2E5),
    surface = FluentCardDark,
    onSurface = Color(0xFFE2E2E5),
    surfaceVariant = Color(0xFF44474B),
    onSurfaceVariant = Color(0xFFC4C6CA),
    outline = Color(0xFF8E9094),
    error = Color(0xFFFFB4AB),
)

private val AppTypography = Typography(
    titleLarge = Typography().titleLarge.copy(fontWeight = FontWeight.SemiBold, fontSize = 22.sp),
    titleMedium = Typography().titleMedium.copy(fontWeight = FontWeight.SemiBold, fontSize = 16.sp),
    bodyMedium = Typography().bodyMedium.copy(fontSize = 14.sp, lineHeight = 20.sp),
    labelMedium = Typography().labelMedium.copy(fontWeight = FontWeight.Medium, fontSize = 13.sp),
)

@Composable
fun CardinalTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    val context = LocalContext.current
    // Material You: на Android 12+ палитра берётся из обоев пользователя,
    // ниже — родная Fluent-палитра приложения.
    val colors = when {
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.S ->
            if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)

        dark -> DarkColors
        else -> LightColors
    }
    MaterialTheme(
        colorScheme = colors,
        typography = AppTypography,
        content = content,
    )
}
