package com.example.colorweber.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.example.colorweber.data.Note
import com.example.colorweber.data.NoteRepository
import com.example.colorweber.data.OnboardingManager
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

class NotesViewModel(
    private val repository: NoteRepository,
    private val onboardingManager: OnboardingManager
) : ViewModel() {

    val notes = repository.allNotes.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5000), emptyList())
    val isOnboardingCompleted = onboardingManager.isOnboardingCompleted.stateIn(viewModelScope, SharingStarted.Eagerly, null)

    fun completeOnboarding() = viewModelScope.launch { onboardingManager.completeOnboarding() }

    fun saveNote(id: Int?, title: String, content: String) = viewModelScope.launch {
        if (title.isBlank() && content.isBlank()) return@launch
        repository.saveNote(Note(id = id ?: 0, title = title, content = content))
    }

    fun deleteNote(note: Note) = viewModelScope.launch { repository.deleteNote(note) }

    suspend fun getNoteById(id: Int) = repository.getNoteById(id)
}
