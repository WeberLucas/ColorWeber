package com.example.colorweber.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val DarkColorScheme = darkColorScheme(
    primary = InterOrange,
    onPrimary = Color.White,
    primaryContainer = Color(0xFF381C08),
    onPrimaryContainer = InterOrangeLight,
    secondary = InterOrangeLight,
    onSecondary = Color.Black,
    background = InterBackgroundDark,
    onBackground = Color(0xFFE8EAED),
    surface = InterSurfaceDark,
    onSurface = Color(0xFFE8EAED),
    surfaceVariant = InterSurfaceDarkVariant,
    onSurfaceVariant = Color(0xFFC4C7C5),
    outline = Color(0xFF3F4148)
)

private val LightColorScheme = lightColorScheme(
    primary = InterOrange,
    onPrimary = Color.White,
    primaryContainer = InterOrangeContainer,
    onPrimaryContainer = InterOnOrangeContainer,
    secondary = InterBlack,
    onSecondary = Color.White,
    background = InterBackgroundLight,
    onBackground = InterBlack,
    surface = InterSurfaceLight,
    onSurface = InterBlack,
    surfaceVariant = Color(0xFFF0F2F5),
    onSurfaceVariant = InterGrey,
    outline = InterLightGrey
)

@Composable
fun ColorWeberTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit
) {
    val colorScheme = if (darkTheme) DarkColorScheme else LightColorScheme

    MaterialTheme(
        colorScheme = colorScheme,
        typography = Typography,
        content = content
    )
}
