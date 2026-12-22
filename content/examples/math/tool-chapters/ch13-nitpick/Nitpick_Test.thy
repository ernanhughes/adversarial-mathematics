theory Nitpick_Test
  imports Main
begin

lemma "xs = ([] :: bool list)"
  nitpick
  oops

end
