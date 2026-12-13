# GDuffy v11

![Regular GDuffy](Scripts/GDuffy.png)
![Lucky GDuffy](Scripts/LuckyGDuffy.png)

With Palworld closed, copy this DuffyBall directory into the UE4SS Mods folder next to PalChaos. Create an empty enabled.txt inside the installed DuffyBall directory and start your solo world. The mod loads the exported meshes and textures directly. Blender is optional.

If UE4SS cannot resolve the script directory, update the fallback path at the top of Scripts/main.lua to match your installation. The mod stores confirmed Lucky instance IDs in Scripts/lucky-ids.txt on your machine. Keep that file when updating.

The party and Palpedia use the regular GDuffy portrait. The clown model appears on individual Lucky Pals. To disable the replacement, close the game and move DuffyBall out of Mods.

For development, run `python scripts/check_duffy.py` and `python scripts/check_identity.py` from the repository root with lupa and Pillow installed. These simulate game calls. The Blender exporters require the separate Duffy_Lift.blend source.
