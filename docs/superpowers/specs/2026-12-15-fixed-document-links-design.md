# Embedded PDF and DjVu links
Do not change the raster renderer. Read only the displayed pages' link maps
off the GTK thread. A broken or unavailable map cannot prevent reading.
Normalize link geometry to displayed paper coordinates before the user's
rotation. Only same-document destinations and explicit HTTP(S) links act.
Reuse the existing Back/Forward buttons and keep the original sheet and
visible position across spreads and zoom. Never execute document actions.
