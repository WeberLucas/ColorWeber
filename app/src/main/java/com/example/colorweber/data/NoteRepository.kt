package com.example.colorweber.data

class NoteRepository(private val noteDao: NoteDao) {
    val allNotes = noteDao.getAllNotes()
    suspend fun getNoteById(id: Int) = noteDao.getNoteById(id)
    suspend fun saveNote(note: Note) = noteDao.upsertNote(note)
    suspend fun deleteNote(note: Note) = noteDao.deleteNote(note)
}
