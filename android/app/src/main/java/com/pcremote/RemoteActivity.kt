package com.pcremote

import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.SurfaceTexture
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.Surface
import android.view.TextureView
import android.view.View
import android.view.ViewConfiguration
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.roundToInt
import kotlin.math.sqrt

/** The PC's screen: shows it, and turns touches and typing into mouse and keyboard. */
class RemoteActivity : Activity(), Link.Events, Gestures.Out, Typing.Out {
    private val ui = Handler(Looper.getMainLooper())
    private val box = ViewBox()
    private val keys by lazy { Keys(this) }
    private val dp get() = resources.displayMetrics.density
    private lateinit var pc: Pc
    private lateinit var root: FrameLayout
    private lateinit var tv: TextureView
    private lateinit var typing: Typing
    private lateinit var row: HorizontalScrollView
    private lateinit var showRow: View
    private lateinit var hideRow: View
    private lateinit var cover: TextView
    private lateinit var blocked: TextView
    private lateinit var arrow: ImageView
    private lateinit var bars: LinearLayout
    private lateinit var moreLine: View
    private lateinit var mainLine: View
    private lateinit var modeKey: TextView
    private lateinit var soundKey: TextView
    @Volatile private var speaker: Speaker? = null
    private lateinit var gestures: Gestures
    var link: Link? = null
    @Volatile private var decoder: VideoDecoder? = null
    @Volatile private var cfg: Config? = null
    private var ime = 0
    private var lastU = 0.5f; private var lastV = 0.5f
    private var backAt = -10_000L
    private val prefs by lazy { getSharedPreferences("settings", MODE_PRIVATE) }
    private val wifi by lazy { Awake(this) }

    // The pointer is drawn here, not in the video, so it moves with the finger without waiting for the network.
    private var px = 0.5f; private var py = 0.5f          // 0..1 on the PC screen
    private var pcX = 0.5f; private var pcY = 0.5f        // where the PC last said it is
    private var here = false; private var shown = true
    private var hotX = 0; private var hotY = 0
    private var movedAt = -10_000L
    private var speed = 1f
    private var restX = 0f; private var restY = 0f
    private var scrollSpeed = 1f
    private var size = 1f
    private var holdMs = Gestures.HOLD_MS

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        resume = b?.getBoolean("resume") ?: false
        pc = Pc(intent.getStringExtra("id")!!, intent.getStringExtra("name")!!, intent.getStringExtra("ip")!!, intent.getIntExtra("port", PORT))
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (Build.VERSION.SDK_INT >= 28) window.attributes = window.attributes.apply {
            layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        }
        val slop = ViewConfiguration.get(this).scaledTouchSlop * 1.3f
        gestures = Gestures(this, slop, 36 * dp).apply { mouse = prefs.getBoolean("mouse", true) }
        speed = prefs.getInt("speed", 50) / 50f
        scrollSpeed = prefs.getInt("scroll", 50) / 50f * if (prefs.getBoolean("flip", false)) -1 else 1
        size = prefs.getInt("size", 50) / 50f
        holdMs = prefs.getInt("hold", Gestures.HOLD_MS.toInt()).toLong()
        build()
        setContentView(root)
        fullscreen()
        root.setOnApplyWindowInsetsListener { _, i ->
            @Suppress("DEPRECATION")
            val now = if (Build.VERSION.SDK_INT >= 30) i.getInsets(WindowInsets.Type.ime()).bottom
                else i.systemWindowInsetBottom.let { if (it > 120 * dp) it else 0 }
            val opened = now > 0 && ime == 0
            ime = now
            layout()
            if (opened) { box.reveal(lastU, lastV); draw() }
            i
        }
        root.addOnLayoutChangeListener { _, l, t, r, bt, ol, ot, or, ob -> if (r - l != or - ol || bt - t != ob - ot) root.post { layout() } }
        row.addOnLayoutChangeListener { _, _, t, _, bt, _, ot, _, ob -> if (bt - t != ob - ot) root.post { layout() } }
        toggleRow(portrait())
    }

    // -- screen
    @SuppressLint("ClickableViewAccessibility")
    private fun build() {
        root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        typing = Typing(this, this)
        root.addView(typing, FrameLayout.LayoutParams((8 * dp).toInt(), (8 * dp).toInt(), Gravity.BOTTOM))
        tv = TextureView(this).apply {
            surfaceTextureListener = object : TextureView.SurfaceTextureListener {
                override fun onSurfaceTextureAvailable(s: SurfaceTexture, w: Int, h: Int) {
                    decoder = VideoDecoder(Surface(s)) { link?.requestKeyframe() }.also { d -> cfg?.let(d::configure) }
                    draw()
                }
                override fun onSurfaceTextureSizeChanged(s: SurfaceTexture, w: Int, h: Int) = draw()
                override fun onSurfaceTextureDestroyed(s: SurfaceTexture): Boolean { decoder?.stop(); decoder = null; return true }
                override fun onSurfaceTextureUpdated(s: SurfaceTexture) {}
            }
            setOnTouchListener { _, e -> touch(e); true }
        }
        root.addView(tv, MATCH_PARENT, MATCH_PARENT)
        arrow = ImageView(this).apply { scaleType = ImageView.ScaleType.FIT_XY; pivotX = 0f; pivotY = 0f; visibility = View.GONE }
        root.addView(arrow, FrameLayout.LayoutParams(1, 1))
        cover = TextView(this).apply {
            gravity = Gravity.CENTER; textSize = 18f; setTextColor(Color.WHITE)
            val p = (28 * dp).toInt(); setPadding(p, p, p, p)
            setBackgroundColor(Color.argb(200, 0, 0, 0))
        }
        root.addView(cover, MATCH_PARENT, MATCH_PARENT)
        blocked = TextView(this).apply {
            text = "Windows is locked or asking for permission. This can only be answered at the PC itself."
            gravity = Gravity.CENTER; textSize = 14f; setTextColor(Color.WHITE)
            val p = (10 * dp).toInt(); setPadding(p, p, p, p)
            setBackgroundColor(Color.rgb(150, 80, 0)); visibility = View.GONE
        }
        root.addView(blocked, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.TOP))

        fun line() = LinearLayout(this).apply { val p = (1 * dp).toInt(); setPadding(p, p, p, 0) }
        val more = line()
        modeKey = key(more, "", "Mouse mode") { setMouse(!gestures.mouse); Toast.makeText(this,
            if (gestures.mouse) "Mouse: slide anywhere to move the pointer, tap to click" else "Touch: tap the thing itself", Toast.LENGTH_SHORT).show() }
        soundKey = key(more, "Sound") { setSound(!prefs.getBoolean("sound", false)) }
        mod(more, "Shift", SHIFT)
        key(more, "Del") { press(0x2E) }
        key(more, "Copy") { link?.copy(); mods = 0 }
        key(more, "Paste") { paste() }
        repeating(key(more, "Vol−", "Volume down") { link?.key(0xAE, 0) })
        repeating(key(more, "Vol+", "Volume up") { link?.key(0xAF, 0) })
        key(more, "⏯", "Play or pause") { link?.key(0xB3, 0) }
        val bar = line()
        key(bar, "✕", "Disconnect") { finish() }
        key(bar, "⌨", "Keyboard") { if (ime > 0) typing.hide() else typing.open() }
        key(bar, "Esc") { press(0x1B) }
        key(bar, "Tab") { press(0x09) }
        mod(bar, "Ctrl", CTRL)
        mod(bar, "Alt", ALT)
        mod(bar, "Win", WIN)
        for ((t, name, vk) in listOf(Triple("←", "Left", 0x25), Triple("↑", "Up", 0x26), Triple("↓", "Down", 0x28), Triple("→", "Right", 0x27))) repeating(key(bar, t, name) { press(vk) })
        hideRow = key(bar, "▾", "Hide keys") { typing.hide(); toggleRow(false) }
        row = HorizontalScrollView(this).apply {
            isFillViewport = true; isHorizontalScrollBarEnabled = false
            setBackgroundColor(Color.rgb(20, 23, 28))
            bars = LinearLayout(this@RemoteActivity).apply {
                addView(more)
                addView(bar)
            }
            moreLine = more; mainLine = bar
            addView(bars, MATCH_PARENT, WRAP_CONTENT)
        }
        root.addView(row, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.BOTTOM))
        showRow = TextView(this).apply {
            text = "⌨"; contentDescription = "Show keys"; textSize = 20f; gravity = Gravity.CENTER; setTextColor(Color.WHITE); alpha = 0.55f
            background = MainActivity.card(Color.rgb(60, 67, 78), 24 * dp)
            setOnClickListener { toggleRow(true); typing.open() }
        }
        setMouse(gestures.mouse)
        paintSound()
        root.addView(showRow, FrameLayout.LayoutParams((46 * dp).toInt(), (46 * dp).toInt(), Gravity.END or Gravity.CENTER_VERTICAL).apply { marginEnd = (10 * dp).toInt() })
    }

    private fun setMouse(on: Boolean) {
        gestures.mouse = on
        prefs.edit().putBoolean("mouse", on).apply()
        modeKey.text = if (on) "Mouse" else "Touch"
        modeKey.background = MainActivity.card(if (on) Color.rgb(27, 127, 75) else KEY, 8 * dp)
    }

    private fun paintSound() {
        soundKey.background = MainActivity.card(if (prefs.getBoolean("sound", false)) Color.rgb(27, 127, 75) else KEY, 8 * dp)
    }

    private fun setSound(on: Boolean) {
        prefs.edit().putBoolean("sound", on).apply()
        paintSound()
        Toast.makeText(this, if (on) "PC sound on" else "PC sound off", Toast.LENGTH_SHORT).show()
        wantSound()
    }

    /** Tell the PC, and have a speaker ready exactly while sound is wanted. */
    private fun wantSound() {
        val on = prefs.getBoolean("sound", false) && cfg != null && link != null
        if (on && speaker == null) speaker = Speaker() else if (!on) { speaker?.stop(); speaker = null }
        link?.sound(on)
    }

    override fun onSound(pcm: ByteArray) { speaker?.play(pcm) }

    private fun paste() {
        val clip = getSystemService(android.content.ClipboardManager::class.java).primaryClip
        val t = if (clip != null && clip.itemCount > 0) clip.getItemAt(0).coerceToText(this).toString() else ""
        if (t.isEmpty()) Toast.makeText(this, "Nothing copied on the phone", Toast.LENGTH_SHORT).show()
        else { typing.restart(); link?.paste(t) }
        mods = 0
    }

    private fun key(bar: LinearLayout, label: String, name: String = label, f: () -> Unit) = TextView(this).apply {
        text = label; contentDescription = name; textSize = 14f; gravity = Gravity.CENTER; setTextColor(Color.WHITE)
        minWidth = (33 * dp).toInt()
        background = MainActivity.card(KEY, 8 * dp)
        setOnClickListener { f() }
        if (name in prefs.getStringSet("hidden", emptySet())!!) visibility = View.GONE
        bar.addView(this, LinearLayout.LayoutParams(WRAP_CONTENT, (44 * dp).toInt(), 1f).apply { val m = (1.5f * dp).toInt(); setMargins(m, m, m, m) })
    }

    /** Ctrl and Alt stay on for the next key or click. Win opens Start; hold it to keep it on (Win + D). */
    private fun mod(bar: LinearLayout, label: String, bit: Int) {
        lateinit var v: TextView
        fun toggle() { mods = mods xor bit }
        v = key(bar, label) { if (bit == WIN && mods and WIN == 0) press(0x5B) else toggle() }
        if (bit == WIN) v.setOnLongClickListener { toggle(); true }
        modViews[bit] = v
    }

    private val modViews = HashMap<Int, TextView>()
    private var mods = 0
        set(v) { field = v; for ((bit, view) in modViews) view.background = MainActivity.card(if (v and bit != 0) Color.rgb(36, 97, 201) else KEY, 8 * dp) }

    @SuppressLint("ClickableViewAccessibility")
    private fun repeating(v: View) {
        val again = object : Runnable { override fun run() { v.callOnClick(); ui.postDelayed(this, 60) } }
        v.setOnLongClickListener { ui.post(again); true }
        v.setOnTouchListener { _, e ->
            if (e.actionMasked == MotionEvent.ACTION_UP || e.actionMasked == MotionEvent.ACTION_CANCEL) ui.removeCallbacks(again)
            false
        }
        v.addOnAttachStateChangeListener(object : View.OnAttachStateChangeListener {
            override fun onViewAttachedToWindow(v: View) {}
            override fun onViewDetachedFromWindow(v: View) = ui.removeCallbacks(again)
        })
    }

    private fun portrait() = resources.configuration.orientation == Configuration.ORIENTATION_PORTRAIT

    private fun toggleRow(on: Boolean) {
        row.visibility = if (on) View.VISIBLE else View.GONE
        showRow.visibility = if (on) View.GONE else View.VISIBLE
        hideRow.visibility = if (portrait()) View.GONE else View.VISIBLE
        // two lines of keys where there is room; one line to swipe along when the phone lies on its side
        bars.orientation = if (portrait()) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
        bars.removeAllViews()
        val w = if (portrait()) MATCH_PARENT else WRAP_CONTENT
        for (v in if (portrait()) listOf(moreLine, mainLine) else listOf(mainLine, moreLine)) bars.addView(v, LinearLayout.LayoutParams(w, WRAP_CONTENT, if (portrait()) 0f else 1f))
        root.post { layout() }
    }

    override fun onConfigurationChanged(c: Configuration) {
        super.onConfigurationChanged(c)
        toggleRow(portrait() || ime > 0)
    }

    private fun layout() {
        row.translationY = -ime.toFloat()
        // keep the keys off the rounded corners and the swipe-home strip when no keyboard is under them
        row.setPadding(0, 0, 0, if (ime > 0 || !portrait()) 0 else (14 * dp).toInt())
        box.area(root.width, root.height, root.height - ime - if (row.visibility == View.VISIBLE) row.height else 0)
        draw()
    }

    private fun draw() {
        if (tv.width == 0) return
        tv.setTransform(Matrix().apply { setScale(box.width / tv.width, box.height / tv.height); postTranslate(box.left, box.top) })
        tv.invalidate()
        drawArrow()
    }

    private fun drawArrow() {
        arrow.visibility = if (here && shown && cfg != null && arrow.drawable != null) View.VISIBLE else View.GONE
        // at least about finger-readable size, however small the picture is
        val k = maxOf(box.scale, 0.75f * dp) * size
        arrow.scaleX = k; arrow.scaleY = k
        arrow.translationX = box.left + px * box.width - hotX * k
        arrow.translationY = box.top + py * box.height - hotY * k
    }

    /** We moved the pointer ourselves: show it at once and tell the PC. */
    private fun pointTo(x: Float, y: Float) {
        px = x.coerceIn(0f, 1f); py = y.coerceIn(0f, 1f)
        here = true
        movedAt = android.os.SystemClock.uptimeMillis()
        link?.move(px, py)
        ui.removeCallbacks(settle)
        ui.postDelayed(settle, SETTLE_MS + 50)
        drawArrow()
    }

    /** Once we stop moving it, the PC is right about where the pointer is (someone may use the mouse there). */
    private val settle = Runnable {
        if (android.os.SystemClock.uptimeMillis() - movedAt >= SETTLE_MS) { px = pcX; py = pcY; drawArrow() }
    }

    private fun fullscreen() {
        if (Build.VERSION.SDK_INT >= 30) {
            window.setDecorFitsSystemWindows(false)
            window.insetsController?.apply {
                hide(WindowInsets.Type.systemBars())
                systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else @Suppress("DEPRECATION") {
            window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
                View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_LAYOUT_STABLE or
                View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
        }
    }

    override fun onWindowFocusChanged(on: Boolean) { super.onWindowFocusChanged(on); if (on) fullscreen() }

    // -- life: connected only while on screen
    /** Connected before, and only minimised since. Android keeps it when it closes the app to save memory; leaving or swiping it away forgets it. */
    private var resume = false

    override fun onSaveInstanceState(b: Bundle) { super.onSaveInstanceState(b); b.putBoolean("resume", link?.resume ?: resume) }

    override fun onStart() {
        super.onStart()
        val name = Settings.Global.getString(contentResolver, "device_name") ?: Build.MODEL ?: "Phone"
        link = Link(pc, keys.phoneId, name, keys.get(pc.id), WifiNet(this), this, resume = resume).also { it.start() }
        wifi.on()
        ui.postDelayed(report, 5000)
    }

    /** Speed numbers for the PC's log, to see where delay comes from. */
    private val report = object : Runnable {
        private var last = 0
        override fun run() {
            decoder?.let { d ->
                link?.stats(org.json.JSONObject().put("shown_fps", (d.shown - last) / 5).put("decode_ms", d.ms.roundToInt())
                    .put("wifi_mbps", wifi.speed()).put("wifi_mhz", wifi.band()).put("wifi_rssi", wifi.signal()).toString())
                last = d.shown
            }
            ui.postDelayed(this, 5000)
        }
    }

    override fun onStop() {
        super.onStop()
        wifi.off()
        speaker?.stop(); speaker = null
        asking?.dismiss(); asking = null
        ui.removeCallbacksAndMessages(null)
        gestures.cancel()
        mods = 0
        link?.let { resume = it.resume; it.close(minimised = !isFinishing) }
        link = null
        cfg = null
        decoder?.configure(null)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val now = android.os.SystemClock.uptimeMillis()
        if (cover.visibility == View.VISIBLE || now - backAt < 2500) { finish(); return }
        backAt = now
        Toast.makeText(this, "Press back again to disconnect", Toast.LENGTH_SHORT).show()
    }

    // -- from the PC (link thread). onStop() drops what is still waiting here.
    private fun ui(f: () -> Unit) { ui.post { if (!isFinishing) f() } }

    private fun say(t: CharSequence) { cover.text = t; cover.visibility = if (t.isEmpty()) View.GONE else View.VISIBLE }

    override fun onStatus(text: String) = ui { say(text) }

    override fun onCode(code: String) = ui {
        say(android.text.SpannableStringBuilder("Type this code on ${pc.name}:\n\n").apply {
            val n = length
            append(code.chunked(if (code.length < 7 && code.length != 4 || code.length == 9) 3 else 4).joinToString(" "))
            setSpan(android.text.style.RelativeSizeSpan(if (code.length <= 8) 3f else 2f), n, length, 0)
            setSpan(android.text.style.StyleSpan(android.graphics.Typeface.BOLD), n, length, 0)
            append("\n\nTo skip this next time, tick \"Don't ask this phone again\" there.")
        })
    }

    override fun onAskAllow() = ui { say("Now press Allow on ${pc.name}.\n\nTo skip this next time, tick \"Don't ask this phone again\" there.") }

    override fun onAskCode(wrong: Boolean) = ui {
        say(if (wrong) "That is not the code." else "")
        val e = EditText(this).apply {
            hint = "Code"; isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
        }
        val frame = LinearLayout(this).apply { val p = (20 * dp).toInt(); setPadding(p, p / 2, p, 0); addView(e, MATCH_PARENT, WRAP_CONTENT) }
        asking?.dismiss()
        asking = AlertDialog.Builder(this).setTitle(if (wrong) "Wrong code, try again" else "Pair with ${pc.name}")
            .setMessage("Type the code that was chosen in PC Remote on the PC.").setView(frame).setCancelable(false)
            .setNegativeButton("Cancel") { _, _ -> finish() }
            .setPositiveButton("Pair") { _, _ -> link?.giveCode(e.text.toString()) }.create().apply {
                window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE)
                show()
            }
    }
    private var asking: AlertDialog? = null

    override fun onPaired(key: ByteArray) = keys.set(pc.id, key)
    override fun onForgotten() = keys.forget(pc.id)

    override fun onConfig(c: Config) {
        cfg = c
        decoder?.configure(c)
        ui { box.pc(c.w, c.h); draw(); wantSound() }
    }

    override fun onVideo(data: ByteArray) { decoder?.feed(data) }
    override fun onBlocked(on: Boolean) = ui { blocked.visibility = if (on) View.VISIBLE else View.GONE }
    override fun onShape(hotX: Int, hotY: Int, w: Int, h: Int, rgba: ByteArray) {
        val b = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        b.setPixels(IntArray(w * h) { i -> Color.argb(rgba[4 * i + 3].toInt() and 255, rgba[4 * i].toInt() and 255, rgba[4 * i + 1].toInt() and 255, rgba[4 * i + 2].toInt() and 255) }, 0, w, 0, 0, w, h)
        ui {
            this.hotX = hotX; this.hotY = hotY
            arrow.setImageBitmap(b)
            arrow.layoutParams = FrameLayout.LayoutParams(w, h)
            drawArrow()
        }
    }

    override fun onPointer(here: Boolean, shown: Boolean, x: Float, y: Float) = ui {
        this.shown = shown
        if (here) { pcX = x; pcY = y }
        if (android.os.SystemClock.uptimeMillis() - movedAt >= SETTLE_MS) { this.here = here; if (here) { px = x; py = y } }
        drawArrow()
    }

    override fun onAllowed(see: Boolean, off: List<String>) = ui {
        say(if (see) "" else "The picture is turned off for this phone on the PC.")
        if (off.isNotEmpty()) Toast.makeText(this, "Turned off on the PC: " + off.joinToString(), Toast.LENGTH_LONG).show()
    }

    override fun onClip(text: String) = ui {
        getSystemService(android.content.ClipboardManager::class.java).setPrimaryClip(android.content.ClipData.newPlainText("PC", text))
        Toast.makeText(this, "Copied to the phone", Toast.LENGTH_SHORT).show()
    }

    override fun onLost() { cfg = null; decoder?.configure(null); ui { blocked.visibility = View.GONE } }

    override fun onEnd(text: String) = ui {
        setResult(RESULT_OK, Intent().putExtra("text", text))
        finish()
    }

    // -- touch
    private val holdTimer = Runnable { gestures.holdTimer() }
    private var axis = 0          // of the current scroll: 1 up/down, 2 sideways
    private var rest = 0f         // scroll distance not sent yet
    private var pressed = false

    private fun touch(e: MotionEvent) {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                if (Build.VERSION.SDK_INT >= 26) tv.requestUnbufferedDispatch(e)
                axis = 0; rest = 0f; restX = 0f; restY = 0f
                gestures.down(e.x, e.y)
                ui.removeCallbacks(holdTimer)
                ui.postDelayed(holdTimer, holdMs)
            }
            MotionEvent.ACTION_POINTER_DOWN -> if (e.pointerCount == 2) gestures.secondDown(e.getX(0), e.getY(0), e.getX(1), e.getY(1))
            MotionEvent.ACTION_MOVE ->
                if (e.pointerCount == 1) gestures.move(e.x, e.y) else gestures.move2(e.getX(0), e.getY(0), e.getX(1), e.getY(1))
            MotionEvent.ACTION_POINTER_UP -> gestures.fingerUp(e.actionIndex == 0)
            MotionEvent.ACTION_UP -> { ui.removeCallbacks(holdTimer); gestures.up(e.eventTime) }
            MotionEvent.ACTION_CANCEL -> { ui.removeCallbacks(holdTimer); gestures.cancel() }
        }
    }

    override fun canPan() = box.canPan()
    override fun hover(x: Float, y: Float) = pointTo(box.toPcX(x), box.toPcY(y))

    override fun nudge(dx: Float, dy: Float) {
        val now = android.os.SystemClock.uptimeMillis()
        val ms = (now - nudgeAt).coerceIn(4, 40)
        nudgeAt = now
        // slow finger = exact, fast finger = far; zoomed in = finer
        val c = cfg ?: return
        val pace = hypot(dx, dy) / dp / ms
        val gain = speed * (1.5f + minOf(pace * 4f, 7f)) / dp / sqrt(box.zoom) * maxOf(1f, c.w / 1920f)
        if (!shown) {  // a game that hides the pointer wants movement, not a place
            restX += dx * gain; restY += dy * gain
            val ix = restX.toInt(); val iy = restY.toInt()
            restX -= ix; restY -= iy
            if (ix != 0 || iy != 0) link?.relative(ix, iy)
            return
        }
        pointTo(px + dx * gain / c.w, py + dy * gain / c.h)
        if (box.canPan()) { box.follow(px, py); draw() }
    }
    private var nudgeAt = 0L

    override fun button(right: Boolean, down: Boolean, x: Float, y: Float) {
        if (down) {
            if (!gestures.mouse && !box.inside(x, y)) return  // the black edge is not the PC
            pressed = true
            if (!gestures.mouse) pointTo(box.toPcX(x), box.toPcY(y))
            lastU = px; lastV = py
            typing.restart()
        } else if (!pressed) return
        else pressed = false
        if (!gestures.mouse && !down) { px = box.toPcX(x); py = box.toPcY(y); drawArrow() }
        link?.button(right, down, (if (down) mods else 0) or (if (gestures.mouse && !shown) STAY else 0), px, py)
        if (!down) mods = 0
    }

    override fun scroll(x: Float, y: Float, dx: Float, dy: Float) {
        if (axis == 0) {
            axis = if (abs(dx) > abs(dy)) 2 else 1
            if (!gestures.mouse) hover(x, y)  // Windows scrolls what is under the pointer
        }
        rest += (if (axis == 1) dy else -dx) / dp * 3.3f * scrollSpeed
        val n = (rest / 30).toInt() * 30  // a quarter notch at a time
        if (n == 0) return
        rest -= n
        link?.scroll(if (axis == 2) n else 0, if (axis == 1) n else 0)
    }

    override fun pan(dx: Float, dy: Float) { box.pan(dx, dy); draw() }
    override fun zoom(factor: Float, x: Float, y: Float, dx: Float, dy: Float) { box.zoomBy(factor, x, y); box.pan(dx, dy); draw() }
    override fun holdStarted() { if (prefs.getBoolean("buzz", true)) root.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS) }

    // -- typing
    private fun press(vk: Int) {
        typing.restart()
        link?.key(vk, mods)
        mods = 0
    }

    override fun typed(s: String) {
        if (mods and SHIFT.inv() != 0 && s.length == 1) {
            link?.char(s[0], mods)
            mods = 0
            typing.post { typing.restart() }
        } else {
            link?.text(if (mods and SHIFT != 0) s.uppercase() else s)
            mods = 0
        }
    }

    override fun erase(count: Int) { repeat(count) { link?.key(0x08, mods); mods = 0 } }
    override fun enter() { link?.key(0x0D, mods); mods = 0 }

    companion object {
        const val CTRL = 1; const val ALT = 2; const val SHIFT = 4; const val WIN = 8
        const val STAY = 0x80
        /** Keys that can be left out in the settings: what they are called there and here. */
        val CHOICE = listOf("Mouse / Touch" to "Mouse mode", "Sound" to "Sound", "Shift" to "Shift", "Del" to "Del", "Copy" to "Copy", "Paste" to "Paste",
            "Volume down" to "Volume down", "Volume up" to "Volume up", "Play or pause" to "Play or pause", "Esc" to "Esc", "Tab" to "Tab",
            "Ctrl" to "Ctrl", "Alt" to "Alt", "Win" to "Win", "Arrow left" to "Left", "Arrow up" to "Up", "Arrow down" to "Down", "Arrow right" to "Right")
        private const val SETTLE_MS = 400L
        private val KEY = Color.rgb(38, 43, 51)
    }
}
