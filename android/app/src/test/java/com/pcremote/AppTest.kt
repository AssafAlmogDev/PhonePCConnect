package com.pcremote

import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.EditorInfo
import android.widget.TextView
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.util.concurrent.TimeUnit
import org.robolectric.annotation.Config as Cfg

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Cfg(sdk = [34], qualifiers = "w400dp-h860dp-port-xhdpi")
class AppTest {
    private val log = ArrayList<String>()

    private inner class Fake(e: Link.Events) : Link(Pc("a", "PC", "127.0.0.1", 9), ByteArray(16), "t", null, Net(), e) {
        override fun move(x: Float, y: Float) { log += "move %.2f %.2f".format(x, y) }
        override fun button(right: Boolean, down: Boolean, mods: Int, x: Float, y: Float) { log += (if (right) "R" else "L") + (if (down) "down" else "up") + " $mods %.2f %.2f".format(x, y) }
        override fun scroll(dx: Int, dy: Int) { log += "scroll $dx $dy" }
        override fun text(s: String) { log += "text $s" }
        override fun key(vk: Int, mods: Int) { log += "key %02x $mods".format(vk) }
        override fun relative(dx: Int, dy: Int) { log += "rel $dx $dy" }
        override fun sound(on: Boolean) { log += "sound $on" }
        override fun copy() { log += "copy" }
        override fun paste(s: String) { log += "paste $s" }
        override fun char(c: Char, mods: Int) { log += "char $c $mods" }
    }

    private fun remote(mouse: Boolean = false): RemoteActivity {
        org.robolectric.RuntimeEnvironment.getApplication().getSharedPreferences("settings", 0).edit().putBoolean("mouse", mouse).commit()
        val i = Intent().putExtra("id", "a").putExtra("name", "DESKTOP-PC").putExtra("ip", "127.0.0.1").putExtra("port", 9)
        val a = Robolectric.buildActivity(RemoteActivity::class.java, i).setup().get()
        a.link!!.close(); a.link = Fake(a)
        a.onConfig(Config(1920, 1080, 1920, 1080, 60)); a.onStatus(""); idle(); log.clear()
        return a
    }

    private fun idle(ms: Long = 50) = shadowOf(Looper.getMainLooper()).idleFor(ms, TimeUnit.MILLISECONDS)
    private fun find(v: View, ok: (View) -> Boolean): View? {
        if (ok(v)) return v
        if (v is ViewGroup) for (i in 0 until v.childCount) find(v.getChildAt(i), ok)?.let { return it }
        return null
    }
    private fun RemoteActivity.key(name: String) = find(window.decorView) { it.contentDescription == name }!!
    private fun RemoteActivity.typing() = find(window.decorView) { it is Typing } as Typing
    private fun shot(v: View, name: String) {
        val dir = File("build/shots").apply { mkdirs() }
        val b = Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888); v.draw(Canvas(b))
        File(dir, "$name.png").outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 90, it) }
    }

    @Test fun typing() {
        val a = remote(); val t = a.typing()
        val c = t.onCreateInputConnection(EditorInfo())!!
        c.deleteSurroundingText(1, 0); assertEquals(listOf("key 08 0"), log); log.clear()
        c.setComposingText("של", 1); c.setComposingText("שלו", 1); c.commitText("שלום", 1); c.commitText(" ", 1)
        assertEquals(listOf("text של", "text ו", "text ם", "text  "), log); log.clear()
        c.deleteSurroundingText(2, 0); assertEquals(listOf("key 08 0", "key 08 0"), log); log.clear()
        c.commitText("😀", 1); c.deleteSurroundingText(2, 0)                                   // one emoji = one backspace
        assertEquals(listOf("text 😀", "key 08 0"), log); log.clear()
        c.commitText("hi\n", 1); idle(); assertEquals(listOf("text hi", "key 0d 0"), log); assertEquals("", t.text.toString()); log.clear()
        for (k in listOf(KeyEvent.KEYCODE_DEL, KeyEvent.KEYCODE_ENTER)) { t.dispatchKeyEvent(KeyEvent(0, k)); t.dispatchKeyEvent(KeyEvent(1, k)); idle() }
        assertEquals(listOf("key 08 0", "key 0d 0"), log); log.clear()
        // autocorrect: only the end that differs is typed again
        c.setComposingText("teh", 1); c.commitText("the", 1); assertEquals(listOf("text teh", "key 08 0", "key 08 0", "text he"), log)
    }

    @Test fun specialKeys() {
        val a = remote(); val c = a.typing().onCreateInputConnection(EditorInfo())!!
        for (n in listOf("Esc", "Tab", "Win", "Left", "Up", "Down", "Right")) a.key(n).performClick()
        assertEquals(listOf("1b", "09", "5b", "25", "26", "28", "27").map { "key $it 0" }, log); log.clear()
        a.key("Ctrl").performClick(); c.commitText("ש", 1); idle(); c.commitText("b", 1)          // on for one key only
        assertEquals(listOf("char ש 1", "text b"), log); log.clear()
        a.key("Win").performLongClick(); c.commitText("d", 1); idle(); assertEquals("char d 8", log.last())
        a.key("Alt").performClick(); a.key("Tab").performClick(); assertEquals("key 09 2", log.last())
        a.key("Ctrl").performClick(); a.key("Ctrl").performClick(); a.key("Esc").performClick(); assertEquals("key 1b 0", log.last())
        a.key("Disconnect").performClick(); assertTrue(a.isFinishing)
    }

    private fun RemoteActivity.touch(action: Int, vararg p: Float, t: Long = 0) {
        val n = p.size / 2
        val e = MotionEvent.obtain(0, t, action, n, Array(n) { MotionEvent.PointerProperties().apply { id = it; toolType = 1 } },
            Array(n) { MotionEvent.PointerCoords().apply { x = p[2 * it]; y = p[2 * it + 1]; pressure = 1f; size = 1f } }, 0, 0, 1f, 1f, 0, 0, 0x1002, 0)
        find(window.decorView) { it is android.view.TextureView }!!.dispatchTouchEvent(e)
    }

    @Test fun touches() {
        val a = remote()
        val v = find(a.window.decorView) { it is android.view.TextureView }!!
        val row = find(a.window.decorView) { it is android.widget.HorizontalScrollView }!!
        val w = v.width.toFloat(); val mid = (v.height - row.height) / 2f
        println("view ${v.width}x${v.height} row ${row.height}")
        a.touch(0, w / 2, mid); a.touch(1, w / 2, mid); assertEquals(listOf("move 0.50 0.50", "Ldown 0 0.50 0.50", "Lup 0 0.50 0.50"), log); log.clear()
        a.touch(0, w / 4, mid); idle(500); a.touch(1, w / 4, mid); assertEquals(listOf("move 0.25 0.50", "Rdown 0 0.25 0.50", "Rup 0 0.25 0.50"), log); log.clear()
        a.touch(0, w / 4, mid); idle(500); a.touch(2, w / 2, mid); a.touch(1, w / 2, mid)
        assertEquals(listOf("move 0.25 0.50", "Ldown 0 0.25 0.50", "move 0.50 0.50", "Lup 0 0.50 0.50"), log); log.clear()
        a.touch(0, w / 2, 20f); a.touch(1, w / 2, 20f); assertTrue(log.isEmpty())                  // black area
        a.touch(0, 200f, mid); a.touch(5 or 0x100, 200f, mid, 400f, mid)
        for (i in 1..20) a.touch(2, 200f, mid - 20 * i, 400f, mid - 20 * i)
        a.touch(6 or 0x100, 200f, mid - 400, 400f, mid - 400); a.touch(1, 200f, mid - 400)
        assertTrue(log[0].startsWith("move")); assertTrue(log.drop(1).isNotEmpty() && log.drop(1).all { it.startsWith("scroll 0 -") })
        println("two fingers 190 dp up = " + log.drop(1).sumOf { it.substringAfterLast(' ').toInt() } + " wheel units"); log.clear()
        a.touch(0, 300f, mid); a.touch(5 or 0x100, 300f, mid, 500f, mid)
        for (i in 1..10) a.touch(2, 300f - 20 * i, mid, 500f + 20 * i, mid)
        a.touch(6 or 0x100, 100f, mid, 700f, mid); a.touch(1, 100f, mid); assertTrue(log.isEmpty())
        a.touch(0, 400f, mid); a.touch(2, 500f, mid); a.touch(2, 600f, mid); a.touch(1, 600f, mid); assertTrue(log.isEmpty())   // zoomed: moves the picture
        a.touch(0, w / 2, mid); a.touch(1, w / 2, mid); assertTrue(log[1].startsWith("Ldown 0 0.4")); println(log)
    }

    @Test fun mouseMode() {
        // it is what you get without choosing anything
        org.robolectric.RuntimeEnvironment.getApplication().getSharedPreferences("settings", 0).edit().clear().commit()
        val m = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        assertTrue((find(m.window.decorView) { it is android.widget.CheckBox } as android.widget.CheckBox).isChecked)
        val a = remote(true)
        a.onShape(0, 0, 12, 19, ByteArray(12 * 19 * 4) { -1 }); a.onPointer(true, true, .5f, .5f); idle()
        val arrow = find(a.window.decorView) { it is android.widget.ImageView }!!
        assertEquals(View.VISIBLE, arrow.visibility); val x0 = arrow.translationX
        // a tap far away from the pointer clicks at the pointer
        a.touch(0, 60f, 60f); a.touch(1, 60f, 60f); assertEquals(listOf("Ldown 0 0.50 0.50", "Lup 0 0.50 0.50"), log); log.clear()
        // a slide moves it, on the phone's screen at once
        a.touch(0, 60f, 900f, t = 0); for (i in 1..10) { idle(10); a.touch(2, 60f + 20 * i, 900f, t = 10L * i) }; a.touch(1, 260f, 900f)
        println("100 dp quick slide: " + log.last()); assertTrue(log.all { it.startsWith("move") && it.endsWith("0.50") }); assertTrue(arrow.translationX > x0 + 50)
        val at = log.last().split(" ")[1]; log.clear()
        // the PC echoes older places while we move: no jumping back. Later the PC's word counts.
        val x1 = arrow.translationX; a.onPointer(true, true, .51f, .5f); assertEquals(x1, arrow.translationX, 0f)
        a.onPointer(true, true, at.toFloat(), .5f); idle(600)
        a.touch(0, 60f, 60f); idle(500); a.touch(1, 60f, 60f); assertEquals("Rdown 0 $at 0.50", log[0]); log.clear()
        a.onPointer(true, true, .1f, .1f); idle(); a.touch(0, 60f, 60f); a.touch(1, 60f, 60f); assertEquals("Ldown 0 0.10 0.10", log[0]); log.clear()
        // a game hides the pointer: plain movement, clicks without a place
        a.onPointer(true, false, .5f, .5f); idle(); assertEquals(View.GONE, arrow.visibility)
        a.touch(0, 60f, 900f, t = 0); for (i in 1..5) { idle(10); a.touch(2, 60f + 20 * i, 900f, t = 10L * i) }; a.touch(1, 160f, 900f)
        assertTrue(log.isNotEmpty() && log.all { it.startsWith("rel ") }); log.clear()
        a.touch(0, 60f, 60f); a.touch(1, 60f, 60f); assertTrue(log[0].startsWith("Ldown 128")); log.clear()
        a.onPointer(true, true, .5f, .5f); idle(600); shot(a.window.decorView, "mouse")
        a.key("Mouse mode").performClick(); a.touch(0, 60f, 60f); a.touch(1, 60f, 60f); assertTrue(log.isEmpty())   // now touch mode: black edge
    }

    @Test fun extras() {
        val a = remote(); val c = a.typing().onCreateInputConnection(EditorInfo())!!
        a.onClip("from pc"); idle()
        assertEquals("from pc", a.getSystemService(android.content.ClipboardManager::class.java).primaryClip!!.getItemAt(0).text.toString())
        for (n in listOf("Copy", "Paste", "Del", "Volume up", "Volume down", "Play or pause")) a.key(n).performClick()
        assertEquals(listOf("copy", "paste from pc", "key 2e 0", "key af 0", "key ae 0", "key b3 0"), log); log.clear()
        a.key("Shift").performClick(); c.commitText("a", 1); c.commitText("b", 1); a.key("Shift").performClick(); a.key("Tab").performClick()
        assertEquals(listOf("text A", "text b", "key 09 4"), log)
        a.onAllowed(false, listOf("typing")); idle(); assertTrue(find(a.window.decorView) { it is TextView && it.text.contains("turned off for this phone") && it.visibility == View.VISIBLE } != null)
        a.onAllowed(true, emptyList()); idle(); assertEquals(null, find(a.window.decorView) { it is TextView && it.text.contains("turned off for this phone") && it.visibility == View.VISIBLE })
    }

    @Test fun soundAndChoices() {
        val p = org.robolectric.RuntimeEnvironment.getApplication().getSharedPreferences("settings", 0)
        var a = remote()
        a.key("Sound").performClick(); assertEquals(listOf("sound true"), log); assertTrue(p.getBoolean("sound", false))
        a.onSound(ByteArray(48000)); Thread.sleep(200)
        a.key("Sound").performClick(); assertEquals("sound false", log.last())
        p.edit().putStringSet("hidden", setOf("Alt", "Copy")).putInt("scroll", 100).putBoolean("flip", true).putInt("hold", 800).commit()
        a = remote()
        assertEquals(View.GONE, a.key("Alt").visibility); assertEquals(View.VISIBLE, a.key("Ctrl").visibility)
        a.touch(0, 400f, 800f); idle(600); a.touch(1, 400f, 800f); assertTrue(log.toString(), log[1].startsWith("Ldown")); log.clear()   // 0.6 s is still a tap now
        a.touch(0, 200f, 800f); a.touch(5 or 0x100, 200f, 800f, 400f, 800f)
        for (i in 1..20) a.touch(2, 200f, 800f - 20 * i, 400f, 800f - 20 * i)
        println("flipped double scroll " + log.drop(1).sumOf { it.substringAfterLast(' ').toInt() }); assertTrue(log.drop(1).all { !it.contains("-") })
        // every key in the chooser exists
        for ((_, n) in RemoteActivity.CHOICE) a.key(n)
        val m = Robolectric.buildActivity(MainActivity::class.java).setup().get()
        find(m.window.decorView) { it.contentDescription == "Settings" }!!.performClick(); idle(); shot(m.window.decorView, "settings")
        p.edit().clear().commit()
    }

    @Test fun minimising() {
        val i = Intent().putExtra("id", "a").putExtra("name", "PC").putExtra("ip", "127.0.0.1").putExtra("port", 9)
        val c = Robolectric.buildActivity(RemoteActivity::class.java, i).setup()
        assertFalse(c.get().link!!.resume); c.get().link!!.resume = true
        c.pause().stop(); c.start().resume(); assertTrue(c.get().link!!.resume)
        val b = android.os.Bundle(); c.pause().stop().saveInstanceState(b).destroy()   // Android needed the memory
        assertTrue(Robolectric.buildActivity(RemoteActivity::class.java, i).setup(b).get().link!!.resume)
        assertFalse(Robolectric.buildActivity(RemoteActivity::class.java, i).setup().get().link!!.resume)   // opened anew
    }

    @Test fun ownCode() {
        val a = remote(); a.onAskCode(true); idle()
        val d = org.robolectric.shadows.ShadowDialog.getLatestDialog() as android.app.AlertDialog
        assertTrue(d.isShowing); shot(d.window!!.decorView, "owncode")
        d.getButton(-1).performClick(); idle(); assertTrue(!d.isShowing && !a.isFinishing)
        a.onAskCode(false); idle(); (org.robolectric.shadows.ShadowDialog.getLatestDialog() as android.app.AlertDialog).getButton(-2).performClick(); idle(); assertTrue(a.isFinishing)
    }

    @Test fun screens() {
        val m = Robolectric.buildActivity(MainActivity::class.java).setup().get(); idle()
        shot(m.window.decorView, "main_empty")
        m.found(Pc("a", "DESKTOP-PC", "192.168.1.20", PORT)); m.found(Pc("a", "DESKTOP-PC", "192.168.1.20", PORT)); idle()
        shot(m.window.decorView, "main")
        find(m.window.decorView) { it is TextView && it.isClickable && it.text.startsWith("DESKTOP") }!!.performClick()
        assertEquals("a", shadowOf(m).nextStartedActivity.getStringExtra("id"))
        find(m.window.decorView) { it.contentDescription == "Settings" }!!.performClick(); idle(); shot(m.window.decorView, "settings_normal")
        val a = remote(true); a.onCode("K7MP2XWQ4RTB"); idle(); shot(a.window.decorView, "code_letters"); a.onCode("042917"); idle(); shot(a.window.decorView, "code")
        a.onStatus(""); a.onBlocked(true); idle(); shot(a.window.decorView, "remote_portrait")
        a.onEnd("bye"); idle(); assertTrue(a.isFinishing)
    }

    @Test @Cfg(qualifiers = "w860dp-h400dp-land-xhdpi") fun landscape() {
        val a = remote(); shot(a.window.decorView, "remote_landscape")
        a.key("Show keys").performClick(); idle(); shot(a.window.decorView, "remote_landscape_keys")
        assertEquals(View.VISIBLE, find(a.window.decorView) { it is android.widget.HorizontalScrollView }!!.visibility)
        a.key("Hide keys").performClick(); idle(); assertEquals(View.VISIBLE, a.key("Show keys").visibility)
    }
}
