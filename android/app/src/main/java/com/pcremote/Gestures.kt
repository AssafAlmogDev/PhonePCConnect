package com.pcremote

import kotlin.math.abs
import kotlin.math.hypot

/**
 * Fingers -> mouse. No Android classes, so it can be tested.
 *
 * Mouse mode (the normal one): the phone is a touchpad. A finger anywhere moves the pointer from where it is,
 * and clicks happen at the pointer, so nothing is hidden under the finger. Direct mode: you touch the thing itself.
 *
 *   tap                      left click (two quick taps land on the same spot = double click)
 *   hold, let go             right click
 *   hold, then move          drag with the left button
 *   move one finger          mouse mode: move the pointer. Direct: move the view when zoomed in, else only the pointer
 *   two fingers, same way    scroll
 *   two fingers, pinch       zoom (and move the view along)
 *
 * Every touch becomes exactly one of these and stays it until all fingers are up,
 * so a drag can't turn into a right click, or a pinch into a scroll or a click.
 */
class Gestures(private val out: Out, private val slop: Float, private val snap: Float) {
    interface Out {
        fun canPan(): Boolean
        fun hover(x: Float, y: Float)
        /** Mouse mode: push the pointer along. */
        fun nudge(dx: Float, dy: Float)
        fun button(right: Boolean, down: Boolean, x: Float, y: Float)
        fun scroll(x: Float, y: Float, dx: Float, dy: Float)
        fun pan(dx: Float, dy: Float)
        fun zoom(factor: Float, x: Float, y: Float, dx: Float, dy: Float)
        fun holdStarted()
    }

    private enum class S { IDLE, PRESSED, HELD, DRAG, PAN, HOVER, NUDGE, TWO, SCROLL, PINCH, DONE }

    var mouse = false
    private var s = S.IDLE
    private var x0 = 0f; private var y0 = 0f      // where the first finger landed
    private var x = 0f; private var y = 0f        // where it is now
    private var cx = 0f; private var cy = 0f; private var dist = 0f              // two fingers: now
    private var cx0 = 0f; private var cy0 = 0f; private var dist0 = 0f           // two fingers: at the start
    private var tapX = 0f; private var tapY = 0f; private var tapT = -10_000L

    fun down(px: Float, py: Float) {
        s = S.PRESSED
        x0 = px; y0 = py; x = px; y = py
    }

    /** Call HOLD_MS after down(). Does nothing if the touch became something else. */
    fun holdTimer() {
        if (s != S.PRESSED) return
        s = S.HELD
        out.holdStarted()
    }

    fun secondDown(ax: Float, ay: Float, bx: Float, by: Float) {
        when (s) {
            S.PRESSED, S.PAN, S.HOVER, S.NUDGE -> { s = S.TWO; pair(ax, ay, bx, by); cx0 = cx; cy0 = cy; dist0 = dist }
            S.HELD -> s = S.DONE
            else -> Unit  // a stray finger does not disturb a drag, scroll or pinch
        }
    }

    fun move(px: Float, py: Float) {
        val dx = px - x; val dy = py - y
        val far = hypot(px - x0, py - y0) > if (mouse) slop * 0.6f else slop
        when (s) {
            S.PRESSED -> {
                if (!far) return
                s = if (mouse) S.NUDGE else if (out.canPan()) S.PAN else S.HOVER
                if (s == S.HOVER) out.hover(px, py)
            }
            S.HELD -> {
                if (!far) return
                s = S.DRAG
                out.button(false, true, x0, y0)
                if (!mouse) out.hover(px, py)
            }
            S.DRAG, S.HOVER -> if (mouse) out.nudge(dx, dy) else out.hover(px, py)
            S.NUDGE -> out.nudge(dx, dy)
            S.PAN -> out.pan(dx, dy)
            else -> Unit
        }
        x = px; y = py
    }

    fun move2(ax: Float, ay: Float, bx: Float, by: Float) {
        val ox = cx; val oy = cy; val od = dist
        if (s == S.DRAG) { move(ax, ay); return }
        if (s != S.TWO && s != S.SCROLL && s != S.PINCH) return
        pair(ax, ay, bx, by)
        if (s == S.TWO) {
            val spread = abs(dist - dist0)
            val travel = hypot(cx - cx0, cy - cy0)
            if (maxOf(spread, travel) < slop) return
            s = if (spread > travel) S.PINCH else S.SCROLL
            return
        }
        if (s == S.PINCH) { if (od > 1f) out.zoom(dist / od, cx, cy, cx - ox, cy - oy) }
        else out.scroll(cx0, cy0, cx - ox, cy - oy)
    }

    /** One of several fingers went up. */
    fun fingerUp(firstFinger: Boolean) {
        if (s == S.DRAG) { if (firstFinger) { out.button(false, false, x, y); s = S.DONE } }
        else s = S.DONE
    }

    fun up(t: Long) {
        when (s) {
            S.PRESSED -> {
                val again = t - tapT < DOUBLE_MS && hypot(x0 - tapX, y0 - tapY) < snap
                if (!again) { tapX = x0; tapY = y0 }
                tapT = t
                out.button(false, true, tapX, tapY)
                out.button(false, false, tapX, tapY)
            }
            S.HELD -> { out.button(true, true, x0, y0); out.button(true, false, x0, y0) }
            S.DRAG -> out.button(false, false, x, y)
            else -> Unit
        }
        s = S.IDLE
    }

    /** Android took the touch away (a call, a system gesture): never leave the button down, never click. */
    fun cancel() {
        if (s == S.DRAG) out.button(false, false, x, y)
        s = S.IDLE
    }

    private fun pair(ax: Float, ay: Float, bx: Float, by: Float) {
        cx = (ax + bx) / 2; cy = (ay + by) / 2; dist = hypot(ax - bx, ay - by)
    }

    companion object {
        const val HOLD_MS = 420L
        const val DOUBLE_MS = 400L
    }
}
