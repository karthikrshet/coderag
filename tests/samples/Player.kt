package game

import game.audio.Sound

/** The player. */
class Player(val name: String) : Entity(), Movable {
    fun jump(height: Int): Boolean { play(height); return Sound.beep() }
    private fun play(x: Int) {}
}

interface Movable {
    fun move()
}
object Registry {
    fun add(player: Player) { player.jump(1) }
}
fun start() { Player("a") }
