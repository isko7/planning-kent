package com.kenttransports.planning

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import kotlin.concurrent.thread

const val SITE = BuildConfig.SITE
const val RELEASE = "https://github.com/isko7/planning-kent/releases/latest/download"
const val AGENT = "KentApp/" + BuildConfig.VERSION_NAME
private const val HOUR = 3600_000L

/** Lecture des missions et du numéro de la dernière version. Jamais sur le fil principal. */
object Fetch {
    class Refused : IOException("jeton refusé")

    /** follow : suivre les redirections. */
    fun open(url: String, headers: Map<String, String> = emptyMap(), follow: Boolean = true): HttpURLConnection =
        (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 15_000
            readTimeout = 30_000   // le serveur et sa base peuvent être endormis
            instanceFollowRedirects = follow
            setRequestProperty("User-Agent", AGENT)
            headers.forEach(::setRequestProperty)
        }

    private fun text(url: String, headers: Map<String, String> = emptyMap(), follow: Boolean = true) = open(url, headers, follow).run {
        try {
            if (responseCode == 401) throw Refused()
            if (responseCode != 200) throw IOException("HTTP $responseCode")
            inputStream.bufferedReader().readText()
        } finally {
            disconnect()
        }
    }

    /** Relit les missions. Vrai si rien n'est à refaire. Un jeton refusé (accès retiré, mot de passe changé) efface tout. */
    @Synchronized
    fun planning(context: Context): Boolean {
        val store = Store(context)
        val token = store.token ?: return true
        val json = try {
            text("$SITE/appli/widgets.json", mapOf("Authorization" to "Bearer $token"))
        } catch (_: Refused) {
            if (store.token == token) store.clear()
            return true
        } catch (_: IOException) {
            return false
        }
        if (store.token != token) return true   // déconnexion entre-temps
        return runCatching {
            store.save(json)
            JSONObject(json).optString("token").takeIf { it.isNotEmpty() }?.let { store.token = it }
        }.isSuccess
    }

    /** Jeton de la personne connectée au site. */
    fun token(cookie: String): JSONObject = JSONObject(text("$SITE/appli/jeton.json", mapOf("Cookie" to cookie, "X-Requested-With" to "XMLHttpRequest"), follow = false))

    fun version(store: Store) {
        store.available = JSONObject(text("$RELEASE/version.json")).getInt("code")
    }
}

/** Les widgets suivent la connexion au site : même personne, mêmes droits. */
object Account {
    private const val COOKIE = "kent_auth="
    private var triedAt = 0L

    /** À chaque page affichée. cookies : ceux du site, tels que la page les envoie. */
    fun follow(context: Context, cookies: String?) {
        val app = context.applicationContext
        val store = Store(app)
        val session = cookies?.split(";")?.map { it.trim() }?.find { it.startsWith(COOKIE) && it.length > COOKIE.length }
        if (session == null) {
            if (store.token != null || store.planning != null) { store.clear(); Refresh.all(app) }
            return
        }
        val mark = MessageDigest.getInstance("SHA-256").digest(session.toByteArray()).joinToString("") { "%02x".format(it) }
        if (store.mark == mark && store.token != null) return
        if (store.mark == mark && System.currentTimeMillis() - triedAt < 60_000L) return
        triedAt = System.currentTimeMillis()
        thread {
            val answer = runCatching { Fetch.token(session) }
            // Compte sans planning, ou mot de passe à changer : pas de widgets. Sans réseau : à la prochaine page.
            val token = answer.getOrNull()
            store.mark = mark
            if (token != null) {
                val account = token.getInt("account")
                if (store.account != account) { store.clear(); store.mark = mark }
                store.account = account
                store.token = token.getString("token")
                Fetch.planning(app)
            }
            Refresh.all(app)
        }
    }
}

/** Toutes les heures quand il y a du réseau, et tout de suite quand on quitte l'appli ou qu'on touche ↻. */
class FetchJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        thread {
            val ok = Fetch.planning(this)
            if (params.jobId == HOURLY) {
                val store = Store(this)
                if (System.currentTimeMillis() - checkedAt > 20 * HOUR) runCatching { Fetch.version(store); checkedAt = System.currentTimeMillis() }
                Update.announce(this)
            }
            Refresh.all(this)
            jobFinished(params, !ok && params.jobId == NOW)
        }
        return true
    }

    override fun onStopJob(params: JobParameters) = true

    companion object {
        private const val HOURLY = 1
        private const val NOW = 2
        private var checkedAt = 0L

        fun schedule(context: Context) {
            val jobs = context.getSystemService(JobScheduler::class.java)
            if (jobs.getPendingJob(HOURLY) == null) jobs.schedule(job(context, HOURLY).setPeriodic(HOUR).setPersisted(true).build())
        }

        fun now(context: Context) {
            if (Store(context).token == null) return
            val jobs = context.getSystemService(JobScheduler::class.java)
            if (jobs.getPendingJob(NOW) == null) jobs.schedule(job(context, NOW).build())
        }

        private fun job(context: Context, id: Int) =
            JobInfo.Builder(id, ComponentName(context, FetchJob::class.java)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
    }
}
