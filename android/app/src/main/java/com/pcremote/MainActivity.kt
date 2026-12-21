package com.pcremote

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.content.res.ColorStateList
import android.net.wifi.WifiManager
import android.os.Bundle
import android.text.InputType
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView

/** Start screen: the PCs on this Wi-Fi. Tap one to control it. */
class MainActivity : Activity() {
    private lateinit var list: LinearLayout
    private lateinit var status: TextView
    private lateinit var note: TextView
    private lateinit var mouse: CheckBox
    private val pcs = LinkedHashMap<String, Pc>()
    private val keys by lazy { Keys(this) }
    private val net by lazy { WifiNet(this) }
    private val prefs by lazy { getSharedPreferences("settings", MODE_PRIVATE) }
    private val multicast by lazy {
        (applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager).createMulticastLock("pcremote").apply { setReferenceCounted(false) }
    }
    private var finder: Finder? = null
    private val dp get() = resources.displayMetrics.density

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        val pad = (24 * dp).toInt()
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }
        fun text(t: String, size: Float, color: Int = Color.WHITE) = TextView(this).apply {
            text = t; textSize = size; setTextColor(color)
            col.addView(this, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = pad / 2 })
        }
        text("PC Remote", 30f).typeface = Typeface.DEFAULT_BOLD
        status = text("", 15f, GRAY)
        note = text("", 15f, Color.rgb(255, 170, 80)).apply { visibility = View.GONE }
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(list, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = pad / 2 })
        text("PC not showing up? Type its address", 15f, BLUE).apply {
            setPadding(0, pad / 2, 0, pad / 2)
            setOnClickListener { askAddress() }
        }
        val help = text("", 14f, GRAY).apply { setLineSpacing(4 * dp, 1f) }
        mouse = CheckBox(this).apply {
            text = "Mouse mode: slide anywhere to move the pointer"; textSize = 15f; setTextColor(Color.WHITE)
            setOnCheckedChangeListener { _, on -> prefs.edit().putBoolean("mouse", on).apply(); help.text = if (on) MOUSE_HELP else TOUCH_HELP }
        }
        help.text = MOUSE_HELP
        val at = col.indexOfChild(help)
        col.addView(mouse, at, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        val more = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; visibility = View.GONE }
        col.addView(TextView(this).apply {
            text = "Settings  ▾"; textSize = 15f; setTextColor(BLUE); setPadding(0, pad / 2, 0, pad / 2); contentDescription = "Settings"
            setOnClickListener {
                val open = more.visibility == View.GONE
                more.visibility = if (open) View.VISIBLE else View.GONE
                text = if (open) "Settings  ▴" else "Settings  ▾"
            }
        }, at + 1)
        col.addView(more, at + 2)
        settings(more)
        setContentView(ScrollView(this).apply { addView(col, MATCH_PARENT, WRAP_CONTENT) })
    }

    private fun settings(box: LinearLayout) {
        fun label(t: String) = TextView(this).apply { text = t; textSize = 14f; setTextColor(GRAY); setPadding(0, (8 * dp).toInt(), 0, 0); box.addView(this) }
        fun slider(name: String, key: String, least: Int, most: Int, normal: Int, show: (Int) -> String) {
            val t = label("")
            fun say(v: Int) { t.text = "$name: ${show(v)}" }
            say(prefs.getInt(key, normal))
            box.addView(SeekBar(this).apply {
                max = most - least; progress = prefs.getInt(key, normal) - least; contentDescription = name
                setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                    override fun onProgressChanged(s: SeekBar, v: Int, user: Boolean) { say(v + least); prefs.edit().putInt(key, v + least).apply() }
                    override fun onStartTrackingTouch(s: SeekBar) {}
                    override fun onStopTrackingTouch(s: SeekBar) {}
                })
            }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        }
        fun check(name: String, key: String, normal: Boolean) = box.addView(CheckBox(this).apply {
            text = name; textSize = 15f; setTextColor(Color.WHITE); isChecked = prefs.getBoolean(key, normal)
            setOnCheckedChangeListener { _, on -> prefs.edit().putBoolean(key, on).apply() }
        })
        slider("Pointer speed", "speed", 10, 175, 50) { "${it * 2}%" }
        slider("Pointer size", "size", 25, 150, 50) { "${it * 2}%" }
        slider("Scroll speed", "scroll", 10, 175, 50) { "${it * 2}%" }
        slider("Hold this long for right click or drag", "hold", 200, 1000, Gestures.HOLD_MS.toInt()) { "%.1f s".format(it / 1000f) }
        check("Scroll the other way round", "flip", false)
        check("Vibrate when a hold starts", "buzz", true)
        check("Play the PC's sound on this phone", "sound", false)
        label("Choose which keys to show").apply {
            setTextColor(BLUE); textSize = 15f; setPadding(0, (12 * dp).toInt(), 0, (12 * dp).toInt())
            setOnClickListener { chooseKeys() }
        }
        label("Back to normal settings").apply {
            setTextColor(BLUE); textSize = 15f; setPadding(0, (12 * dp).toInt(), 0, (12 * dp).toInt())
            setOnClickListener {
                prefs.edit().apply { for (k in listOf("mouse", "speed", "size", "scroll", "hold", "flip", "buzz", "sound", "hidden")) remove(k) }.apply()
                recreate()
            }
        }
    }

    private fun chooseKeys() {
        val all = RemoteActivity.CHOICE
        val hidden = prefs.getStringSet("hidden", emptySet())!!.toMutableSet()
        AlertDialog.Builder(this).setTitle("Keys to show")
            .setMultiChoiceItems(all.map { it.first }.toTypedArray(), BooleanArray(all.size) { all[it].second !in hidden }) { _, i, on ->
                if (on) hidden -= all[i].second else hidden += all[i].second
                prefs.edit().putStringSet("hidden", hidden.toSet()).apply()
            }.setPositiveButton("Done", null).show()
    }

    override fun onStart() {
        super.onStart()
        runCatching { multicast.acquire() }
        mouse.isChecked = prefs.getBoolean("mouse", true)
        pcs.clear()
        prefs.getString("manual", null)?.split("\n")?.takeIf { it.size == 3 }?.let { pcs[it[0]] = Pc(it[0], it[1], it[2], PORT) }
        show()
        finder = Finder(net, { pc -> runOnUiThread { found(pc) } }).also { it.start() }
    }

    override fun onStop() {
        super.onStop()
        finder?.stop()
        finder = null
        runCatching { multicast.release() }
    }

    fun found(pc: Pc) {
        val old = pcs.put(pc.id, pc)
        if (old == null || old.name != pc.name) show()
    }

    private fun show() {
        status.text = when {
            pcs.isNotEmpty() -> "Tap your PC"
            net.localIp() == null -> "This phone isn't on Wi-Fi. Connect it to the same Wi-Fi as the PC."
            else -> "Looking for your PC…\nOpen PCRemote.exe on it. Phone and PC must be on the same Wi-Fi."
        }
        list.removeAllViews()
        val pad = (18 * dp).toInt()
        for ((id, pc) in pcs) list.addView(TextView(this).apply {
            val paired = keys.get(id) != null
            text = android.text.SpannableStringBuilder(pc.name).apply {
                val n = length
                append(if (paired) "\nTap to connect" else "\nNew. Tap to pair")
                setSpan(android.text.style.RelativeSizeSpan(0.7f), n, length, 0)
                setSpan(android.text.style.ForegroundColorSpan(GRAY), n, length, 0)
            }
            textSize = 20f; setTextColor(Color.WHITE); setPadding(pad, pad, pad, pad)
            background = card(Color.rgb(38, 43, 51), 14 * dp)
            isClickable = true
            setOnClickListener { open(id) }
        }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { bottomMargin = pad / 2 })
    }

    private fun open(id: String) {
        val pc = pcs[id] ?: return
        say("")
        @Suppress("DEPRECATION")
        startActivityForResult(Intent(this, RemoteActivity::class.java)
            .putExtra("id", pc.id).putExtra("name", pc.name).putExtra("ip", pc.ip).putExtra("port", pc.port), 1)
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(req: Int, res: Int, data: Intent?) = say(data?.getStringExtra("text") ?: "")

    private fun say(t: String) {
        note.text = t
        note.visibility = if (t.isEmpty()) View.GONE else View.VISIBLE
    }

    private fun askAddress() {
        val e = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_PHONE; hint = "192.168.1.20"; isSingleLine = true
        }
        val box = LinearLayout(this).apply { val p = (20 * dp).toInt(); setPadding(p, p / 2, p, 0); addView(e, MATCH_PARENT, WRAP_CONTENT) }
        AlertDialog.Builder(this).setTitle("Address of the PC")
            .setMessage("PC Remote on the PC shows it at the bottom of its window.")
            .setView(box).setNegativeButton("Cancel", null)
            .setPositiveButton("Connect") { _, _ -> tryAddress(e.text.toString().trim()) }.show()
    }

    private fun tryAddress(ip: String) {
        if (!Regex("""(\d{1,3}\.){3}\d{1,3}""").matches(ip)) { say("An address looks like 192.168.1.20"); return }
        say("Trying $ip…")
        Thread {
            val pc = Lan.ask(net, ip, PORT, 3000)
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                if (pc == null) say("No PC Remote at $ip. Is it open on the PC, and allowed in Windows Firewall?")
                else {
                    prefs.edit().putString("manual", "${pc.id}\n${pc.name}\n${pc.ip}").apply()
                    found(pc)
                    open(pc.id)
                }
            }
        }.start()
    }

    companion object {
        val GRAY = Color.rgb(154, 163, 174)
        val BLUE = Color.rgb(91, 155, 255)
        private const val HELP = "Two quick taps  –  double click\nHold, let go  –  right click\nHold, then move  –  drag\n" +
            "Two fingers up or down  –  scroll\n"
        const val MOUSE_HELP = "Slide anywhere  –  move the pointer\nTap anywhere  –  click at the pointer\n" + HELP + "Pinch  –  zoom, the picture follows the pointer\nBack twice  –  disconnect"
        const val TOUCH_HELP = "Tap  –  click there\n" + HELP + "Pinch  –  zoom, then one finger moves the picture\nBack twice  –  disconnect"

        fun card(color: Int, radius: Float) = RippleDrawable(ColorStateList.valueOf(Color.argb(60, 255, 255, 255)),
            GradientDrawable().apply { setColor(color); cornerRadius = radius }, null)
    }
}
