package com.pcremote

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class GesturesTest {
    private val log = ArrayList<String>()
    private var zoomed = false
    private val g = Gestures(object : Gestures.Out {
        override fun canPan() = zoomed
        override fun hover(x: Float, y: Float) { log += "hover" }
        override fun button(right: Boolean, down: Boolean, x: Float, y: Float) { log += (if (right) "R" else "L") + (if (down) "down" else "up") + " ${x.toInt()},${y.toInt()}" }
        override fun nudge(dx: Float, dy: Float) { log += "nudge" }
        override fun scroll(x: Float, y: Float, dx: Float, dy: Float) { log += "scroll" }
        override fun pan(dx: Float, dy: Float) { log += "pan" }
        override fun zoom(factor: Float, x: Float, y: Float, dx: Float, dy: Float) { log += "zoom" }
        override fun holdStarted() { log += "hold" }
    }, 20f, 60f)
    private fun kinds() = log.map { it.substringBefore(' ') }.distinct()

    @Test fun tap() { g.down(100f, 100f); g.move(105f, 104f); g.up(50); g.holdTimer(); assertEquals(listOf("Ldown 100,100", "Lup 100,100"), log) }

    @Test fun doubleTapLandsOnTheSameSpot() {
        g.down(100f, 100f); g.up(0); g.down(120f, 110f); g.up(200)
        assertEquals(List(2) { listOf("Ldown 100,100", "Lup 100,100") }.flatten(), log)
        log.clear(); g.down(130f, 110f); g.up(5000); assertEquals("Ldown 130,110", log[0])          // slow: a new place
        log.clear(); g.down(400f, 110f); g.up(5100); assertEquals("Ldown 400,110", log[0])          // far: a new place
    }

    @Test fun longPressIsRightClickOnly() { g.down(100f, 100f); g.holdTimer(); g.move(108f, 100f); g.up(900); assertEquals(listOf("hold", "Rdown 100,100", "Rup 100,100"), log) }

    @Test fun holdAndMoveIsDragOnly() {
        g.down(100f, 100f); g.holdTimer(); g.move(200f, 100f); g.move(300f, 100f); g.up(900)
        assertEquals(listOf("hold", "Ldown 100,100", "hover", "hover", "Lup 300,100"), log)
    }

    @Test fun swipeNeverClicks() {
        g.down(0f, 0f); g.move(100f, 0f); g.holdTimer(); g.move(200f, 0f); g.up(900); assertEquals(listOf("hover"), kinds())
        log.clear(); zoomed = true
        g.down(0f, 0f); g.move(100f, 0f); g.holdTimer(); g.move(200f, 0f); g.up(900); assertEquals(listOf("pan"), kinds())
    }

    @Test fun mouseMode() {
        g.mouse = true; zoomed = true
        g.down(0f, 0f); g.move(100f, 0f); g.move(200f, 0f); g.holdTimer(); g.up(900); assertEquals(listOf("nudge"), kinds())
        log.clear(); g.down(10f, 10f); g.up(2000); assertEquals(listOf("Ldown", "Lup"), kinds())
        log.clear(); g.down(10f, 10f); g.holdTimer(); g.up(4000); assertEquals(listOf("hold", "Rdown", "Rup"), kinds())
        log.clear(); g.down(10f, 10f); g.holdTimer(); g.move(90f, 10f); g.move(190f, 10f); g.up(6000); assertEquals(listOf("hold", "Ldown", "nudge", "Lup"), kinds())
        log.clear(); g.down(10f, 10f); g.move(90f, 10f); g.move(95f, 10f); g.secondDown(95f, 10f, 200f, 10f)
        for (i in 1..9) g.move2(95f, 10f + 9 * i, 200f, 10f + 9 * i)
        g.fingerUp(true); g.up(7000); assertEquals(listOf("nudge", "scroll"), kinds())
    }

    @Test fun twoFingersScrollOnly() {
        g.down(100f, 100f); g.secondDown(100f, 100f, 200f, 100f)
        for (i in 1..20) g.move2(100f, 100f + 10 * i, 203f, 100f + 10 * i)
        g.move2(100f, 300f, 320f, 300f)  // fingers drift apart late: still a scroll
        g.holdTimer(); g.fingerUp(false); g.move(150f, 500f); g.up(900)
        assertEquals(listOf("scroll"), kinds())
    }

    @Test fun pinchOnly() {
        g.down(100f, 100f); g.secondDown(100f, 100f, 200f, 100f)
        for (i in 1..20) g.move2(100f - 10 * i, 100f, 200f + 10 * i, 100f)
        g.fingerUp(true); g.move(500f, 500f); g.up(900)
        assertEquals(listOf("zoom"), kinds())
    }

    @Test fun twoFingerTapAndLateSecondFingerDoNothing() {
        g.down(100f, 100f); g.secondDown(100f, 100f, 200f, 100f); g.holdTimer(); g.fingerUp(false); g.up(100); assertTrue(log.isEmpty())
        g.down(100f, 100f); g.holdTimer(); g.secondDown(100f, 100f, 200f, 100f); g.fingerUp(false); g.up(900); assertEquals(listOf("hold"), log)
    }

    @Test fun dragAlwaysLetsGo() {
        g.down(0f, 0f); g.holdTimer(); g.move(100f, 0f); g.secondDown(100f, 0f, 300f, 0f); g.move2(150f, 0f, 300f, 0f); g.fingerUp(true); g.move(300f, 0f); g.up(1)
        assertEquals(1, log.count { it.startsWith("Lup") })
        log.clear(); g.down(0f, 0f); g.holdTimer(); g.move(100f, 0f); g.cancel(); g.up(2); assertEquals("Lup 100,0", log.last())
        log.clear(); g.down(0f, 0f); g.cancel(); g.holdTimer(); g.up(3); assertTrue(log.isEmpty())
    }

    @Test fun picturePlacement() {
        val b = ViewBox(); b.pc(1920, 1080)
        b.area(2400, 1080, 1080)                                   // landscape: bars left and right
        assertEquals(1920f, b.width, .1f); assertEquals(240f, b.left, .1f); assertEquals(false, b.canPan()); assertEquals(false, b.inside(100f, 500f))
        b.area(1080, 2400, 2250)                                   // portrait: full width, right shape
        assertEquals(1080f, b.width, .1f); assertEquals(607.5f, b.height, .1f); assertEquals(0.5f, b.toPcY((2250) / 2f), .001f)
        val u = b.toPcX(300f); val v = b.toPcY(1100f)
        b.zoomBy(5f, 300f, 1100f); assertEquals(u, b.toPcX(300f), .001f); assertEquals(v, b.toPcY(1100f), .001f); assertTrue(b.canPan())
        b.pan(99999f, 0f); assertEquals(0f, b.left, .1f); b.pan(-99999f, 0f); assertEquals(1080f, b.left + b.width, .1f)
        b.zoomBy(0.01f, 0f, 0f); assertEquals(1f, b.zoom, 0f)
        b.area(2400, 1080, 400); b.reveal(.5f, .95f)               // keyboard in landscape: the text box stays visible
        val y = b.top + .95f * b.height; assertTrue(y > 0 && y < 400); assertTrue(b.canPan())
        b.area(2400, 1080, 1080); assertEquals(0f, b.top, .1f)
        b.zoomBy(4f, 0f, 0f)                                       // zoomed: the pointer is always in view, corners too
        for ((u, w) in listOf(0f to 0f, 1f to 1f, .5f to .1f, 0f to 1f)) { b.follow(u, w); val px = b.left + u * b.width; val py = b.top + w * b.height
            assertTrue("$u $w: $px $py", px in -1f..2401f && py in -1f..1081f) }
    }
}
