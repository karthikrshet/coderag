import Foundation

/// Songs in order.
class Playlist: Collection, Codable {
    init(name: String) { load() }
    func load() { store.read(); self.sort() }
    func sort() {}
}

struct Song { let title: String }
protocol Playable { func play() }
extension Song: Playable { func play() { start() } }
func start() { _ = Playlist(name: "a") }
