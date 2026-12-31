package com.kenttransports.planning

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.core.net.toUri
import kotlin.concurrent.thread

/** Liens vers un autre site. Flightradar24 et Paris Aéroport s'ouvrent dans leur appli si elle est installée. */
object FlightApps {
    private val APPS = mapOf("www.flightradar24.com" to "com.flightradar24free", "www.parisaeroport.fr" to "fr.aeroportsdeparis.myairport")

    fun open(context: Context, uri: Uri) {
        val app = APPS[uri.host]
        val page = Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE)
        if (app != null) {
            if (start(context, Intent(page).setPackage(app))) return
            // Installée, mais elle ne sait pas ouvrir ce vol : on l'ouvre quand même, le numéro prêt à coller.
            val home = context.packageManager.getLaunchIntentForPackage(app)
            if (home != null && start(context, home)) return number(uri)?.let { copy(context, it) } ?: Unit
        }
        if (!start(context, page)) Toast.makeText(context, R.string.no_app, Toast.LENGTH_LONG).show()
    }

    private fun start(context: Context, intent: Intent) = try {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        true
    } catch (_: ActivityNotFoundException) {
        false
    } catch (_: SecurityException) {
        false
    }

    /** Numéro du vol d'une adresse : « …/data/flights/xx1234 », ou « cKey=AAAAMMJJ » + compagnie (3) + numéro (5). */
    fun number(uri: Uri): String? {
        val key = uri.getQueryParameter("cKey")
        val text = if (key != null) key.drop(8).take(8) else uri.path.orEmpty().substringAfter("/data/flights/", "")
        return text.filter { it.isLetterOrDigit() }.uppercase().takeIf { it.isNotEmpty() }
    }

    private fun copy(context: Context, number: String) {
        context.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText(number, number))
        Toast.makeText(context, context.getString(R.string.number_copied, number), Toast.LENGTH_LONG).show()
    }
}

/** Boutons des vols d'un widget. Celui de Flightradar24 passe par le site, qui choisit entre la carte en direct et la fiche du vol. */
class OpenActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val uri = intent.data ?: return finish()
        if (uri.host != SITE.toUri().host) return go(uri)
        if (uri.path?.startsWith(FR24) != true) {
            startActivity(Intent(Intent.ACTION_VIEW, uri, this, StartActivity::class.java))
            return finish()
        }
        thread {
            val answer = runCatching {
                Fetch.open(uri.toString(), follow = false).run {
                    connectTimeout = 4_000
                    readTimeout = 6_000
                    try { getHeaderField("Location") } finally { disconnect() }
                }
            }.getOrNull()
            val number = uri.pathSegments.getOrNull(2).orEmpty().lowercase()
            val target = answer?.takeIf { it.startsWith("https://www.flightradar24.com/") } ?: "https://www.flightradar24.com/data/flights/$number"
            runOnUiThread { if (!isDestroyed) go(target.toUri()) }
        }
    }

    private fun go(uri: Uri) {
        FlightApps.open(this, uri)
        finish()
    }

    companion object {
        const val FR24 = "/suivi-vol/fr24/"
    }
}
