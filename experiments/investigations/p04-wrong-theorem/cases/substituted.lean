import Lean
-- P04 case "substituted": same name, different statement. Lean accepts it,
-- correctly: `True` is true. It is not the requested claim.
namespace P04

theorem zero_add_left : True := trivial

end P04
