package com.kenttransports.planning

import android.app.Activity
import android.app.AlarmManager
import android.app.Application
import android.app.job.JobScheduler
import android.appwidget.AppWidgetManager
import android.content.ClipboardManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageInfo
import android.graphics.Bitmap
import android.graphics.Canvas
import android.net.Uri
import android.view.View
import android.view.ViewGroup
import android.webkit.WebResourceRequest
import android.widget.EditText
import android.widget.TextView
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowAlertDialog
import org.robolectric.shadows.ShadowToast
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLConnection
import java.net.URLStreamHandler
import java.util.function.Function

/** Parcours de l'appli : connexion, déconnexion, liens, widgets, recherche de vol. Aux deux bouts des versions d'Android, sans réseau : le site
    est imité ici. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [28, 31, 36], qualifiers = "fr-w411dp-h890dp-xhdpi", application = Application::class)
class AppTest {
    private val context: Context get() = RuntimeEnvironment.getApplication()
    private val store get() = Store(context)
    private val jobs get() = context.getSystemService(JobScheduler::class.java)
    private val alarms get() = shadowOf(context.getSystemService(AlarmManager::class.java)).scheduledAlarms
    private val asked = java.util.Collections.synchronizedList(mutableListOf<String>())

    /** Réponse du site : (adresse, jeton, cookie, suivre) → code, « Location », contenu. */
    private fun site(answer: (String, String, String) -> List<String>) {
        System.getProperties()["kent.site"] = Function<Array<String>, Array<String>> { (url, token, cookie) -> asked += url; answer(url, token, cookie).toTypedArray() }
    }

    @Before fun network() {
        site { _, _, _ -> listOf("503", "", "") }
        runCatching {   // une seule fois par machine virtuelle
            URL.setURLStreamHandlerFactory { scheme -> if (scheme == "https") Imitation() else null }
        }
    }

    private class Imitation : URLStreamHandler() {
        override fun openConnection(url: URL): URLConnection = object : HttpURLConnection(url) {
            private val answer by lazy {
                @Suppress("UNCHECKED_CAST")
                (System.getProperties()["kent.site"] as Function<Array<String>, Array<String>>).apply(arrayOf(url.toString(), getRequestProperty("Authorization").orEmpty(), getRequestProperty("Cookie").orEmpty()))
            }
            override fun connect() {}
            override fun disconnect() {}
            override fun usingProxy() = false
            override fun getResponseCode() = answer[0].toInt()
            override fun getHeaderField(name: String?) = if (name == "Location") answer[1].ifEmpty { null } else null
            override fun getInputStream() = answer[2].byteInputStream()
        }
    }

    private fun until(what: String, done: () -> Boolean) {
        repeat(200) { shadowOf(android.os.Looper.getMainLooper()).idle(); if (done()) return; Thread.sleep(20) }
        throw AssertionError("jamais : $what")
    }

    private fun shot(activity: Activity, name: String) {
        val view = activity.window.decorView
        val bitmap = Bitmap.createBitmap(view.width.coerceAtLeast(1), view.height.coerceAtLeast(1), Bitmap.Config.ARGB_8888)
        view.draw(Canvas(bitmap))
        File("build/rendu").mkdirs()
        File("build/rendu/$name-${android.os.Build.VERSION.SDK_INT}.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    private fun texts(view: View): List<String> = if (view is ViewGroup) (0 until view.childCount).flatMap { texts(view.getChildAt(it)) } else if (view is TextView) listOf(view.text.toString()) else emptyList()
    private fun press(view: View, text: String): Boolean = if (view is ViewGroup) (0 until view.childCount).any { press(view.getChildAt(it), text) } else view is TextView && view.text.toString() == text && view.performClick()

    private fun follow(app: StartActivity, url: String) = app.web.webViewClient.shouldOverrideUrlLoading(app.web, object : WebResourceRequest {
        override fun getUrl() = Uri.parse(url)
        override fun isForMainFrame() = true
        override fun isRedirect() = false
        override fun hasGesture() = true
        override fun getMethod() = "GET"
        override fun getRequestHeaders() = emptyMap<String, String>()
    })

    /** L'appli s'ouvre sur le site et se rouvre sur la page où on l'a laissée. */
    @Test fun opening() {
        val c = Robolectric.buildActivity(StartActivity::class.java).setup()
        val app = c.get()
        assertEquals("$SITE/", shadowOf(app.web).lastLoadedUrl)
        assertTrue(app.web.settings.userAgentString.contains("KentApp/"))
        c.newIntent(Intent(Intent.ACTION_VIEW, Uri.parse("$SITE/missions/3")))
        assertEquals("$SITE/missions/3", shadowOf(app.web).lastLoadedUrl)
        c.newIntent(Intent(Intent.ACTION_VIEW, Uri.parse("https://exemple.com/")))
        assertEquals("$SITE/missions/3", shadowOf(app.web).lastLoadedUrl)
        @Suppress("DEPRECATION") app.onBackPressed()   // « retour » sur la première page : l'appli passe derrière, sans se fermer
        assertFalse(app.isFinishing)
        // Bouton Flightradar24 d'un email : son appli, pas une page du site.
        c.newIntent(Intent(Intent.ACTION_VIEW, Uri.parse("$SITE/suivi-vol/fr24/XX1234/2027-03-10/signature")))
        assertEquals(OpenActivity::class.java.name, shadowOf(app).nextStartedActivity.component!!.className)
    }

    @Test fun links() {
        val app = Robolectric.buildActivity(StartActivity::class.java).setup().get()
        assertFalse(follow(app, "$SITE/missions/1"))
        assertTrue(follow(app, "$SITE/appli/"))
        assertEquals(SettingsActivity::class.java.name, shadowOf(app).nextStartedActivity.component!!.className)
        for (url in listOf("tel:0100000000", "mailto:demo@example.com", "https://www.google.com/maps/dir/?api=1", "$SITE.exemple.com/")) {
            assertTrue(url, follow(app, url))
            val opened = shadowOf(app).nextStartedActivity
            assertEquals(url, opened.dataString); assertNull(opened.`package`)
        }
    }

    // ---------------------------------------------------------------- Flightradar24 et Paris Aéroport
    private val vol = "https://www.flightradar24.com/data/flights/xx1234"
    private fun install(name: String, opens: Boolean) {
        val packages = shadowOf(context.packageManager)
        packages.installPackage(PackageInfo().apply { packageName = name; applicationInfo = android.content.pm.ApplicationInfo().also { it.packageName = name } })
        val main = ComponentName(name, "$name.Main")
        packages.addActivityIfNotPresent(main)
        packages.addIntentFilterForActivity(main, IntentFilter(Intent.ACTION_MAIN).apply { addCategory(Intent.CATEGORY_LAUNCHER) })
        if (opens) packages.addIntentFilterForActivity(main, IntentFilter(Intent.ACTION_VIEW).apply {
            addCategory(Intent.CATEGORY_DEFAULT); addCategory(Intent.CATEGORY_BROWSABLE); addDataScheme("https"); addDataAuthority("www.flightradar24.com", null) })
    }

    private fun opened(url: String): Intent {
        val app = context as Application
        shadowOf(app).checkActivities(true)   // comme un vrai téléphone : personne pour ouvrir, erreur
        val browser = ComponentName("com.exemple.navigateur", "com.exemple.navigateur.Main")
        shadowOf(context.packageManager).addActivityIfNotPresent(browser)
        shadowOf(context.packageManager).addIntentFilterForActivity(browser, IntentFilter(Intent.ACTION_VIEW).apply { addCategory(Intent.CATEGORY_DEFAULT); addCategory(Intent.CATEGORY_BROWSABLE); addDataScheme("https") })
        while (shadowOf(app).nextStartedActivity != null) { /* oublie les précédentes */ }
        FlightApps.open(context, Uri.parse(url))
        return shadowOf(app).nextStartedActivity
    }

    @Test fun withoutFlightApp() { val i = opened(vol); assertNull(i.`package`); assertEquals(vol, i.dataString) }
    @Test fun withFlightApp() { install("com.flightradar24free", opens = true); val i = opened(vol); assertEquals("com.flightradar24free", i.`package`); assertEquals(vol, i.dataString) }

    /** L'appli est là mais ne sait pas ouvrir l'adresse : elle s'ouvre quand même, le numéro copié. */
    @Test fun flightAppWithoutLinks() {
        install("fr.aeroportsdeparis.myairport", opens = false)
        val i = opened("https://www.parisaeroport.fr/fr/passagers/vols/vol-arrivee/cdg?cKey=20270310XX++1234CDG+XXX")
        assertEquals("fr.aeroportsdeparis.myairport", i.component!!.packageName); assertEquals(Intent.ACTION_MAIN, i.action)
        assertEquals("XX1234", context.getSystemService(ClipboardManager::class.java).primaryClip!!.getItemAt(0).text)
        assertEquals("XX1234 copié : collez-le dans la recherche.", ShadowToast.getTextOfLatestToast())
        assertNull(FlightApps.number(Uri.parse("https://www.parisaeroport.fr/")))
    }

    /** Bouton d'un widget : le site dit où aller (carte en direct ou fiche) ; sans réponse, la fiche du vol. */
    @Test fun widgetFlightButton() {
        fun target(): String {
            val c = Robolectric.buildActivity(OpenActivity::class.java, Intent(Intent.ACTION_VIEW, Uri.parse("$SITE/suivi-vol/fr24/XX1234/2027-03-10/signature"))).setup().get()
            until("ouverture") { c.isFinishing }
            return shadowOf(context as Application).nextStartedActivity.dataString!!
        }
        assertEquals(vol, target())
        site { _, _, _ -> listOf("302", "https://www.flightradar24.com/48.86,2.35/9", "") }; assertEquals("https://www.flightradar24.com/48.86,2.35/9", target())
        site { _, _, _ -> listOf("302", "https://exemple.com/", "") }; assertEquals(vol, target())
        val c = Robolectric.buildActivity(OpenActivity::class.java, Intent(Intent.ACTION_VIEW, Uri.parse("$SITE/suivi-vol/?mode=vol"))).setup().get()
        assertEquals(StartActivity::class.java.name, shadowOf(c).nextStartedActivity.component!!.className); assertTrue(c.isFinishing)
    }

    // ---------------------------------------------------------------- compte
    private fun kent(json: String = Sample.json(), account: Int = 1) = site { url, token, cookie ->
        when {
            url == "$SITE/appli/jeton.json" && cookie == "kent_auth=session$account" -> listOf("200", "", """{"ok":true,"token":"jeton$account","account":$account}""")
            url == "$SITE/appli/widgets.json" && token == "Bearer jeton$account" -> listOf("200", "", json)
            url == "$SITE/appli/widgets.json" -> listOf("401", "", "{}")
            else -> listOf("302", "$SITE/connexion", "")
        }
    }

    @Test fun signInAndOut() {
        kent()
        Account.follow(context, "autre=1"); assertTrue(asked.isEmpty())   // pas connecté : rien n'est demandé
        Account.follow(context, "autre=1; kent_auth=session1")
        until("missions reçues") { store.planning != null }
        assertEquals("jeton1", store.token); assertEquals(1, store.account)
        until("widgets redessinés") { jobs.getPendingJob(1) != null }
        asked.clear(); Account.follow(context, "kent_auth=session1"); Thread.sleep(100); assertTrue(asked.isEmpty())   // déjà fait
        // Une autre personne se connecte : ses missions remplacent les précédentes.
        kent(Sample.json(admin = false), 2)
        Account.follow(context, "kent_auth=session2")
        until("autre compte") { store.account == 2 && store.planning?.admin == false }
        Account.follow(context, "kent_auth="); assertNull(store.planning); assertNull(store.token)
        assertFalse(File(context.filesDir, "missions.json").exists())
    }

    @Test fun fetching() {
        store.token = "jeton1"; kent(Sample.json(token = "neuf"))
        assertTrue(Fetch.planning(context)); assertEquals("neuf", store.token); assertNotNull(store.planning)
        site { _, _, _ -> listOf("500", "", "") }; assertFalse(Fetch.planning(context)); assertNotNull(store.planning)   // panne : les missions gardées restent
        site { _, _, _ -> listOf("200", "", "<html>") }; assertFalse(Fetch.planning(context)); assertNotNull(store.planning)
        kent(); assertTrue(Fetch.planning(context)); assertNull(store.planning); assertNull(store.token)                 // accès retiré : tout est effacé
        assertTrue(Fetch.planning(context))
    }

    // ---------------------------------------------------------------- widgets
    private fun ready(json: String = Sample.json()) { store.token = "jeton1"; store.save(json) }

    @Test fun widgets() {
        val manager = shadowOf(AppWidgetManager.getInstance(context))
        val ids = Kind.entries.associateWith { manager.createWidget(it.type, R.layout.widget_loading) }
        fun texts(kind: Kind) = texts(manager.getViewFor(ids.getValue(kind)))
        Refresh.all(context)
        assertEquals(listOf("Ouvrez l'appli et connectez-vous pour voir les missions ici."), texts(Kind.MONTH)); assertTrue("Numéro de vol" in texts(Kind.SEARCH)); assertTrue(alarms.isEmpty())
        ready()
        Refresh.all(context)
        assertTrue("Tous les chauffeurs" in texts(Kind.MONTH)); assertTrue("Nouvel OM" in texts(Kind.SHORTCUTS))
        assertEquals(1, alarms.count { it.type == AlarmManager.RTC })
        val month = ids.getValue(Kind.MONTH)
        RefreshReceiver().onReceive(context, Intent(RefreshReceiver.MOVE).setData(Uri.parse("kent://widget/$month/1"))); assertEquals(1, store.offset(month))
        RefreshReceiver().onReceive(context, Intent(RefreshReceiver.MOVE).setData(Uri.parse("kent://widget/$month/0"))); assertEquals(0, store.offset(month))
        RefreshReceiver().onReceive(context, Intent(RefreshReceiver.PINNED).setData(Uri.parse("kent://pin/2")).putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, month))
        assertTrue("EXEMPLE Sam" in texts(Kind.MONTH))
        RefreshReceiver().onReceive(context, Intent(RefreshReceiver.FETCH)); assertNotNull(jobs.getPendingJob(2))
        MonthWidget().onDeleted(context, intArrayOf(month)); assertEquals(0, store.driver(month))
        // Un chauffeur ne voit que ce qui le concerne, même si un administrateur avait réglé ce widget.
        store.setDriver(month, 2); ready(Sample.json(admin = false)); Refresh.all(context)
        assertFalse("EXEMPLE Sam" in texts(Kind.MONTH)); assertFalse("Nouvel OM" in texts(Kind.SHORTCUTS)); assertEquals(listOf("Ce widget est réservé aux administrateurs."), texts(Kind.CHECK))
        ready(Sample.json(admin = false, planning = false)); Refresh.all(context)
        assertEquals(listOf("Votre compte n'a pas de planning à afficher."), texts(Kind.WEEK))
    }

    @Test fun listLines() {
        ready()
        val list = Robolectric.buildService(ListService::class.java).create().get().onGetViewFactory(Intent().setData(Uri.parse("kent://list/LIST/7")))
        list.onDataSetChanged(); assertNull(list.getViewAt(10_000)); assertEquals(5, list.viewTypeCount)
    }

    @Test fun chooseDriver() {
        ready()
        fun open() = Robolectric.buildActivity(WidgetDriverActivity::class.java, Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, 7)).setup().get()
        val c = open()
        shadowOf(ShadowAlertDialog.getLatestAlertDialog()).clickOnItem(2)
        assertEquals(2, store.driver(7)); assertTrue(c.isFinishing); assertEquals(Activity.RESULT_OK, shadowOf(c).resultCode)
        ready(Sample.json(admin = false))
        val d = open(); assertTrue(d.isFinishing); assertEquals(Activity.RESULT_OK, shadowOf(d).resultCode); assertEquals(0, store.driver(7))
    }

    // ---------------------------------------------------------------- écrans
    @Test fun settings() {
        shot(Robolectric.buildActivity(SettingsActivity::class.java).setup().get(), "reglages-deconnecte")
        kent(); ready(); store.available = 99
        val app = Robolectric.buildActivity(SettingsActivity::class.java).setup().get()
        until("missions relues") { asked.any { it.endsWith("widgets.json") } }
        shot(app, "reglages")
        val all = texts(app.window.decorView)
        assertTrue(all.toString(), "Nouvelle version de l'appli" in all && "Widgets" in all)
        ready(Sample.json(admin = false)); val own = texts(Robolectric.buildActivity(SettingsActivity::class.java).setup().get().window.decorView)
        assertFalse("À vérifier" in own)
    }

    /** Ajout d'un widget depuis les réglages : l'administrateur choisit d'abord le chauffeur. */
    @Test fun addFromSettings() {
        kent(); ready()
        val manager = shadowOf(AppWidgetManager.getInstance(context)).apply { setRequestPinAppWidgetSupported(true) }
        val app = Robolectric.buildActivity(SettingsActivity::class.java).setup().get()
        until("missions relues") { asked.any { it.endsWith("widgets.json") } }
        shot(app, "reglages-widgets")
        for (kind in Kind.entries) assertTrue(kind.name, context.getString(kind.title) in texts(app.window.decorView))
        assertTrue(press(app.window.decorView, "Raccourcis")); assertNull(ShadowAlertDialog.getLatestAlertDialog())
        assertTrue(press(app.window.decorView, "Semaine")); shadowOf(ShadowAlertDialog.getLatestAlertDialog()).clickOnItem(1)
        assertNotNull(manager)
    }

    @Test fun newVersion() {
        store.available = 99
        Robolectric.buildActivity(StartActivity::class.java).setup()
        assertEquals(99, store.proposed); assertNotNull(ShadowAlertDialog.getLatestAlertDialog())
    }

    @Test fun flightSearch() {
        fun open() = Robolectric.buildActivity(FlightSearchActivity::class.java).setup().get()
        val today = java.time.LocalDate.now(PARIS)
        val c = open()
        shot(c, "recherche")
        val field = c.findViewById<EditText>(R.id.number)
        press(c.window.decorView, "Suivre ce vol"); assertNotNull(field.error); assertNull(shadowOf(c).nextStartedActivity)
        field.setText("xx 1234"); press(c.window.decorView, "Demain"); press(c.window.decorView, "Suivre ce vol")
        val i = shadowOf(c).nextStartedActivity
        assertEquals("$SITE/suivi-vol/?mode=vol&numero=XX1234&date=${today.plusDays(1)}", i.dataString); assertEquals(StartActivity::class.java.name, i.component!!.className); assertTrue(c.isFinishing)
        val d = open(); d.findViewById<EditText>(R.id.number).setText("XX1234"); press(d.window.decorView, "Ouvrir dans Flightradar24")
        assertEquals(vol, shadowOf(d).nextStartedActivity.dataString)
        val e = open(); press(e.window.decorView, "Orly")
        assertEquals("$SITE/suivi-vol/?mode=aeroport&aeroport=ORY&sens=arrivees", shadowOf(e).nextStartedActivity.dataString)
    }
}
