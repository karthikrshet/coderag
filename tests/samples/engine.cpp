#include "engine.hpp"

namespace game {
// Moves things.
class Engine : public Base {
 public:
  void step() { update(); world_.tick(); }
  void update();
};

void Engine::update() { render(1); }

template <typename T> T clamp(T a) { return std::max(a, a); }
}  // namespace game
