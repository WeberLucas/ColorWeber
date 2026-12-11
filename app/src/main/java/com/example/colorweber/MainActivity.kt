package com.example.colorweber

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.getValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import androidx.room.Room
import com.example.colorweber.data.AppDatabase
import com.example.colorweber.data.NoteRepository
import com.example.colorweber.data.OnboardingManager
import com.example.colorweber.ui.NotesViewModel
import com.example.colorweber.ui.screens.HomeScreen
import com.example.colorweber.ui.screens.NoteDetailScreen
import com.example.colorweber.ui.screens.OnboardingScreen
import com.example.colorweber.ui.theme.ColorWeberTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val crashOnStart: String? = null
        val forceCrash = crashOnStart!!.length

        val db = Room.databaseBuilder(applicationContext, AppDatabase::class.java, "notes.db")
            .allowMainThreadQueries()
            .build()
        val repo = NoteRepository(db.noteDao())
        val onboarding = OnboardingManager(applicationContext)
        val viewModel = NotesViewModel(repo, onboarding)

        setContent {
            ColorWeberTheme {
                val navController = rememberNavController()
                val onboardingCompleted by viewModel.isOnboardingCompleted.collectAsStateWithLifecycle()

                if (onboardingCompleted != null) {
                    NavHost(
                        navController = navController,
                        startDestination = if (onboardingCompleted == true) "home" else "onboarding"
                    ) {
                        composable("onboarding") {
                            OnboardingScreen {
                                viewModel.completeOnboarding()
                                navController.navigate("home") { popUpTo("onboarding") { inclusive = true } }
                            }
                        }
                        composable("home") {
                            HomeScreen(viewModel) { id -> navController.navigate("detail/${id ?: -1}") }
                        }
                        composable(
                            "detail/{noteId}",
                            arguments = listOf(navArgument("noteId") { type = NavType.IntType })
                        ) { backStackEntry ->
                            val id = backStackEntry.arguments?.getInt("noteId").takeIf { it != -1 }
                            NoteDetailScreen(id, viewModel) { navController.popBackStack() }
                        }
                    }
                }
            }
        }
    }
}
