package com.kenttransports.planning

import android.content.Context
import android.content.SharedPreferences
import androidx.core.content.edit
import java.io.File
import java.time.Instant
import java.time.LocalDateTime

/** Ce que l'appli garde sur le téléphone : le jeton des widgets, leurs réglages et les missions à afficher. Tout, sauf les réglages,
    s'efface à la déconnexion. */
class Store(context: Context) {
    private val p: SharedPreferences = context.getSharedPreferences("kent", Context.MODE_PRIVATE)
    private val file = File(context.filesDir, "missions.json")

    /** Jeton des widgets : il ne sert qu'à lire les missions (site : app/auth.py). */
    var token: String?
        get() = p.getString("token", null)
        set(v) = p.edit { putString("token", v) }

    /** Empreinte de la connexion au site pour laquelle ce jeton a été demandé. */
    var mark: String?
        get() = p.getString("mark", null)
        set(v) = p.edit { putString("mark", v) }
    var account: Int
        get() = p.getInt("account", 0)
        set(v) = p.edit { putInt("account", v) }

    /** Dernière version publiée (0 : inconnue), celle déjà annoncée par une notification, et celle proposée à l'ouverture. */
    var available: Int
        get() = p.getInt("available", 0)
        set(v) = p.edit { putInt("available", v) }
    var announced: Int
        get() = p.getInt("announced", 0)
        set(v) = p.edit { putInt("announced", v) }
    var proposed: Int
        get() = p.getInt("proposed", 0)
        set(v) = p.edit { putInt("proposed", v) }

    // ---------------------------------------------------------------- missions
    val fetchedAt: Long get() = if (file.exists()) file.lastModified() else 0
    val fetched: LocalDateTime get() = LocalDateTime.ofInstant(Instant.ofEpochMilli(fetchedAt), PARIS)
    val planning: Planning? get() = read(file)

    fun save(json: String) {
        Planning.parse(json)   // une réponse inattendue ne remplace pas les missions gardées
        val next = File(file.path + ".new")
        next.writeText(json)
        check(next.renameTo(file)) { "missions non enregistrées" }
    }

    /** Déconnexion : plus aucune mission sur le téléphone. */
    fun clear() {
        file.delete()
        p.edit { remove("token").remove("mark").remove("account") }
    }

    // ---------------------------------------------------------------- réglages d'un widget
    /** Chauffeur affiché ; 0 : tous. */
    fun driver(widget: Int) = p.getInt("driver:$widget", 0)
    fun setDriver(widget: Int, driver: Int) = p.edit { putInt("driver:$widget", driver) }

    /** Mois ou semaine affichés par rapport à aujourd'hui (flèches). Passé dix minutes, le widget
        revient à aujourd'hui dès qu'il se redessine. */
    fun offset(widget: Int) = if (System.currentTimeMillis() - p.getLong("moved:$widget", 0) < 10 * 60_000L) p.getInt("offset:$widget", 0) else 0
    fun setOffset(widget: Int, offset: Int) = p.edit { putInt("offset:$widget", offset).putLong("moved:$widget", System.currentTimeMillis()) }
    fun remove(widgets: IntArray) = p.edit { for (id in widgets) remove("driver:$id").remove("offset:$id").remove("moved:$id") }

    companion object {
        // Relues par chaque widget et chaque liste : une seule lecture par fichier reçu.
        private var kept: Triple<String, Long, Planning>? = null

        @Synchronized
        private fun read(file: File): Planning? {
            if (!file.exists()) return null
            val at = file.lastModified()
            kept?.let { (path, time, planning) -> if (path == file.path && time == at) return planning }
            return runCatching { Planning.parse(file.readText()) }.getOrNull()?.also { kept = Triple(file.path, at, it) }
        }
    }
}
