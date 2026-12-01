package com.example.colorweber.data

import android.content.Context
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map

val Context.dataStore by preferencesDataStore(name = "settings")

class OnboardingManager(private val context: Context) {
    private val onboardingKey = booleanPreferencesKey("onboarding_completed")

    val isOnboardingCompleted: Flow<Boolean> = context.dataStore.data
        .map { it[onboardingKey] ?: false }

    suspend fun completeOnboarding() {
        context.dataStore.edit { it[onboardingKey] = true }
    }
}
