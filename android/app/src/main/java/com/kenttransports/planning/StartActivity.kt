package com.kenttransports.planning

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.MimeTypeMap
import android.webkit.RenderProcessGoneDetail
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import android.window.OnBackInvokedDispatcher
import androidx.annotation.VisibleForTesting
import androidx.core.content.FileProvider
import androidx.core.net.toUri
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import java.io.File
import kotlin.concurrent.thread

/** L'appli : le site en plein écran, affiché ici même et non par le navigateur. Dans le menu du site, « Appli » ouvre SettingsActivity. */
class StartActivity : Activity() {
    @VisibleForTesting internal lateinit var web: WebView
    private lateinit var bar: View
    private lateinit var root: LinearLayout
    private lateinit var offline: View
    private lateinit var progress: ProgressBar
    private var failed = false
    private var files: ValueCallback<Array<Uri>>? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.userAgentString += " $AGENT"   // le site laisse à l'appli le soin d'ouvrir Flightradar24 et Paris Aéroport
            setBackgroundColor(getColor(R.color.bg))
            webViewClient = Client()
            webChromeClient = Chrome()
            addJavascriptInterface(Bridge(), "KentApp")
            setDownloadListener { url, _, disposition, type, _ -> document(url, disposition, type) }
        }
        offline = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(getColor(R.color.bg))
            isClickable = true
            visibility = View.GONE
            addView(TextView(context).apply { setText(R.string.no_network); textSize = 17f; gravity = Gravity.CENTER; setPadding(48, 48, 48, 48); setTextColor(getColor(R.color.text)) })
            addView(Button(context).apply { setText(R.string.retry); isAllCaps = false; setOnClickListener { web.reload() } }, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        }
        progress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            progressTintList = ColorStateList.valueOf(getColor(R.color.accent))
            progressBackgroundTintList = ColorStateList.valueOf(0)
            visibility = View.GONE
        }
        bar = View(this)
        root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(bar, LinearLayout.LayoutParams(MATCH_PARENT, 0))
            addView(FrameLayout(context).apply {
                addView(web)
                addView(offline)
                addView(progress, FrameLayout.LayoutParams(MATCH_PARENT, dp(3), Gravity.TOP))
            }, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        }
        setContentView(root)
        // Le site s'arrête au bord des barres du téléphone et du clavier.
        WindowCompat.setDecorFitsSystemWindows(window, false)
        ViewCompat.setOnApplyWindowInsetsListener(root) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
            bar.layoutParams = bar.layoutParams.apply { height = bars.top }
            root.setPadding(bars.left, 0, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        colors(resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES)
        if (Build.VERSION.SDK_INT >= 33) onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT) { back() }

        if (savedInstanceState == null || web.restoreState(savedInstanceState) == null) {
            if (!open(intent)) web.loadUrl("$SITE/")
        }
    }

    /** Page demandée par un widget, un raccourci ou un lien du site touché dans une autre appli. L'icône, elle, retrouve la page déjà ouverte. */
    private fun open(intent: Intent): Boolean {
        val uri = intent.data ?: return false
        if (!isSite(uri) || settings(uri)) return false
        if (uri.path?.startsWith(OpenActivity.FR24) == true) {   // bouton d'un email : Flightradar24, pas une page du site
            startActivity(Intent(this, OpenActivity::class.java).setData(uri))
            return false
        }
        web.loadUrl(uri.toString())
        return true
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        open(intent)
        if (web.url == null) web.loadUrl("$SITE/")
    }

    override fun onStart() {
        super.onStart()
        Refresh.all(this)
        val store = Store(this)
        if (!Update.available(store) || store.proposed == store.available) return
        store.proposed = store.available
        AlertDialog.Builder(this).setTitle(R.string.update_available)
            .setPositiveButton(R.string.update_install) { _, _ -> startActivity(Intent(this, SettingsActivity::class.java)) }
            .setNegativeButton(R.string.later, null)
            .show()
    }

    override fun onResume() {
        super.onResume()
        web.onResume()
    }

    override fun onPause() {
        web.onPause()
        CookieManager.getInstance().flush()   // la connexion reste, même si Android ferme l'appli
        super.onPause()
    }

    /** On vient peut-être de modifier une mission : les widgets la relisent. */
    override fun onStop() {
        super.onStop()
        if (!isChangingConfigurations) FetchJob.now(this)
    }

    override fun onSaveInstanceState(out: Bundle) {
        super.onSaveInstanceState(out)
        web.saveState(out)
    }

    override fun onDestroy() {
        root.removeAllViews()
        web.destroy()
        super.onDestroy()
    }

    /** Page précédente ; à la première, l'appli passe derrière sans se fermer. */
    private fun back() {
        if (web.canGoBack()) web.goBack() else moveTaskToBack(true)
    }

    // Android 15 et moins. Android 16 et plus : onBackInvokedDispatcher, dans onCreate.
    @SuppressLint("GestureBackNavigation") @Deprecated("Remplacé dans Android 16")
    override fun onBackPressed() = back()

    private fun isSite(uri: Uri) = uri.scheme == "https" && uri.host == SITE.toUri().host

    private fun settings(uri: Uri): Boolean {
        if (uri.path?.trimEnd('/') != "/appli") return false
        startActivity(Intent(this, SettingsActivity::class.java))
        return true
    }

    /** Bord du haut de la couleur du bandeau du site, bord du bas de celle de la page. */
    private fun colors(dark: Boolean) {
        val config = Configuration(resources.configuration)
        config.uiMode = config.uiMode and Configuration.UI_MODE_NIGHT_MASK.inv() or if (dark) Configuration.UI_MODE_NIGHT_YES else Configuration.UI_MODE_NIGHT_NO
        val themed = createConfigurationContext(config)
        bar.setBackgroundColor(themed.getColor(R.color.top))
        root.setBackgroundColor(themed.getColor(R.color.bg))
        WindowCompat.getInsetsController(window, root).apply { isAppearanceLightStatusBars = false; isAppearanceLightNavigationBars = !dark }
    }

    /** Appelé par le site (templates/_theme.html) : thème affiché, qui peut être différent de celui du téléphone. */
    private inner class Bridge {
        @JavascriptInterface fun theme(dark: Boolean) = runOnUiThread { if (!isDestroyed) colors(dark) }
    }

    /** PDF d'une mission, agenda… : téléchargé avec la session du site, puis ouvert dans l'appli du téléphone faite pour. */
    private fun document(url: String, disposition: String?, type: String?) {
        if (!isSite(url.toUri())) return FlightApps.open(this, url.toUri())
        progress.visibility = View.VISIBLE
        progress.isIndeterminate = true
        val cookies = CookieManager.getInstance().getCookie(SITE).orEmpty()
        thread {
            val file = runCatching {
                val folder = File(cacheDir, "documents")
                folder.deleteRecursively()   // le précédent
                folder.mkdirs()
                val file = File(folder, URLUtil.guessFileName(url, disposition, type).replace('/', '_'))
                val http = Fetch.open(url, mapOf("Cookie" to cookies))
                try {
                    check(http.responseCode == 200 && http.contentType?.startsWith("text/html") != true) { "HTTP ${http.responseCode}" }
                    http.inputStream.use { input -> file.outputStream().use { input.copyTo(it) } }
                } finally {
                    http.disconnect()
                }
                file
            }.getOrNull()
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                progress.isIndeterminate = false
                progress.visibility = View.GONE
                if (file == null) toast(R.string.document_failed) else show(file, type)
            }
        }
    }

    private fun show(file: File, type: String?) {
        val uri = FileProvider.getUriForFile(this, "$packageName.documents", file)
        val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(file.extension.lowercase()) ?: type?.substringBefore(";") ?: "*/*"
        val view = Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        try { startActivity(view) } catch (_: ActivityNotFoundException) { toast(R.string.no_app) }
    }

    private fun toast(text: Int) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()

    private inner class Client : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (isSite(request.url)) return settings(request.url)
            if (request.isForMainFrame) FlightApps.open(this@StartActivity, request.url)
            return true
        }

        override fun onPageStarted(view: WebView, url: String, favicon: android.graphics.Bitmap?) { failed = false }
        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) { failed = true; offline.visibility = View.VISIBLE }
        }
        override fun onPageFinished(view: WebView, url: String) {
            if (failed) return
            offline.visibility = View.GONE
            if (isSite(url.toUri())) Account.follow(this@StartActivity, CookieManager.getInstance().getCookie(SITE))
        }

        /** Android a repris la mémoire de la page : on la rouvre au lieu de laisser l'appli se fermer. */
        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            if (!isDestroyed) recreate()
            return true
        }
    }

    private inner class Chrome : WebChromeClient() {
        /** Le serveur peut mettre une seconde ou deux à répondre : on voit que la page arrive. */
        override fun onProgressChanged(view: WebView, done: Int) {
            if (progress.isIndeterminate) return
            progress.progress = done
            progress.visibility = if (done < 100) View.VISIBLE else View.GONE
        }

        /** Pièce jointe d'une mission ou d'un devis. */
        override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
            files?.onReceiveValue(null)
            files = callback
            // Le site annonce des extensions (« .pdf ») : Android ne connaît que les types.
            val types = params.acceptTypes.flatMap { it.split(",") }.map { it.trim() }.mapNotNull {
                if (it.startsWith(".")) MimeTypeMap.getSingleton().getMimeTypeFromExtension(it.drop(1).lowercase()) else it.takeIf { "/" in it }
            }.distinct()
            val pick = Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType(types.singleOrNull() ?: "*/*")
                .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.mode == FileChooserParams.MODE_OPEN_MULTIPLE)
            if (types.size > 1) pick.putExtra(Intent.EXTRA_MIME_TYPES, types.toTypedArray())
            return try { startActivityForResult(pick, 1); true } catch (_: ActivityNotFoundException) { files = null; false }
        }
    }

    @Deprecated("Simple et suffisant ici")
    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        super.onActivityResult(code, result, data)
        val clip = data?.clipData
        val picked = if (result != RESULT_OK) null else if (clip != null) Array(clip.itemCount) { clip.getItemAt(it).uri } else data?.data?.let { arrayOf(it) }
        files?.onReceiveValue(picked)
        files = null
    }
}
