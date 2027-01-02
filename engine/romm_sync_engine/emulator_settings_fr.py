"""The French of emulator_settings. Names it doesn't have stay as they are."""

FRENCH = {
    # Sections
    'Graphics': 'Graphismes', 'Image quality': "Qualité d'image", 'Screen': 'Écran',
    'Performance': 'Performances', 'System': 'Système', 'Sound': 'Son',
    # Values
    'On': 'Activé', 'Off': 'Désactivé', 'Automatic': 'Automatique', 'Original': "D'origine",
    'Original (360p)': "D'origine (360p)", 'Original (480p)': "D'origine (480p)",
    'Original (544p)': "D'origine (544p)", 'Original (720p)': "D'origine (720p)",
    'Software': 'Logiciel', 'Nearest': 'Au plus proche', 'Bilinear': 'Bilinéaire',
    'Bicubic': 'Bicubique', 'Bicubic (Hermite)': 'Bicubique (Hermite)',
    'Sharp bilinear': 'Bilinéaire net', 'Area': 'Par zone',
    'Bilinear (forced)': 'Bilinéaire (forcé)', 'Bilinear (as on PS2)': 'Bilinéaire (comme la PS2)',
    'Bilinear (forced, except sprites)': 'Bilinéaire (forcé, sauf les sprites)',
    'Minimum': 'Minimale', 'Basic': 'De base', 'Medium': 'Moyenne', 'High': 'Haute',
    'Full (slow)': 'Complète (lente)', 'Maximum (very slow)': 'Maximale (très lente)',
    'Scaled': "À l'échelle", 'Unscaled': 'Sans mise à l\'échelle', 'Force 32-bit': 'Forcer 32 bits',
    'Automatic (4:3 or 3:2)': 'Automatique (4:3 ou 3:2)', 'Stretch': 'Étirer',
    'Weave, top first': 'Entrelacer, haut en premier',
    'Weave, bottom first': 'Entrelacer, bas en premier',
    'Bob, top first': 'Bob, haut en premier', 'Bob, bottom first': 'Bob, bas en premier',
    'Blend, top first': 'Fondre, haut en premier', 'Blend, bottom first': 'Fondre, bas en premier',
    'Adaptive, top first': 'Adaptatif, haut en premier',
    'Adaptive, bottom first': 'Adaptatif, bas en premier', 'Adaptive': 'Adaptative',
    'Smooth': 'Doux', 'Sharp': 'Net', 'Sharpen': 'Accentuer',
    'Sharpen and resize': 'Accentuer et agrandir', 'Scanlines': 'Lignes de balayage',
    'Diagonal': 'Diagonal', 'Triangular': 'Triangulaire', 'Wave': 'Ondes', 'Lottes CRT': 'CRT Lottes', 'CRT Pi': 'CRT Pi',
    'Mild': 'Léger', 'Moderate': 'Modéré', 'Maximum': 'Maximal',
    'Wait for each shader': 'Attendre chaque shader', 'Asynchronous': 'Asynchrone',
    'Asynchronous, with interpreter': 'Asynchrone, avec interpréteur',
    'Interpreter only (slow)': 'Interpréteur seul (lent)', 'As the screen': "Comme l'écran",
    'As on PS3': 'Comme la PS3', 'Safe': 'Sûr', 'Double buffering': 'Double tampon',
    'Triple buffering': 'Triple tampon', 'As the console': 'Comme la console',
    'Keep the shape': 'Garder les proportions',
    'Ubershaders only (slow)': 'Ubershaders seuls (lent)',
    'Ubershaders until ready': "Ubershaders en attendant",
    'Leave it out until ready': "Ne pas l'afficher en attendant",
    'As the game asks': 'Selon le jeu', 'Relaxed': 'Souple', 'Docked': 'Sur le socle',
    'Handheld': 'Portable', 'SMAA (low)': 'SMAA (bas)', 'SMAA (medium)': 'SMAA (moyen)',
    'SMAA (high)': 'SMAA (haut)', 'SMAA (ultra)': 'SMAA (ultra)', 'Precise': 'Précis',
    'As the game draws it': 'Comme le jeu la dessine', 'As large as fits': 'Aussi grande que possible',
    'Original size': "Taille d'origine", 'FXAA (extreme)': 'FXAA (extrême)', 'Fast': 'Rapide',
    'Accurate': 'Précise',
    # Names and explanations shared by several
    'Internal resolution': 'Résolution interne',
    'How finely the game is drawn. Higher is sharper and needs a stronger graphics card.':
        "La finesse du dessin. Plus haut, c'est plus net et demande une carte graphique plus puissante.",
    'How finely the game is drawn. Higher is sharper, needs a stronger graphics card, and some '
    'effects look wrong.':
        "La finesse du dessin. Plus haut, c'est plus net, mais demande une carte graphique plus "
        "puissante et fausse certains effets.",
    'Aspect ratio': "Format d'image",
    'The shape of the picture. Stretch fills the whole screen.':
        "La forme de l'image. Étirer remplit tout l'écran.",
    'The shape of the picture.': "La forme de l'image.",
    'V-Sync': 'Synchronisation verticale',
    'Stops the picture from tearing. Can add a little delay to the controls.':
        "Évite que l'image se déchire. Peut retarder un peu les commandes.",
    'Renderer': 'Moteur de rendu',
    'What draws the picture. If a game shows glitches or runs slowly, try another one.':
        "Ce qui dessine l'image. Si un jeu s'affiche mal ou est lent, essayez-en un autre.",
    'Anisotropic filtering': 'Filtrage anisotrope',
    'Keeps floors and walls sharp when seen at an angle.':
        "Garde les sols et les murs nets vus de biais.",
    'Anti-aliasing': 'Anticrénelage', 'Smooths jagged edges.': 'Adoucit les bords en escalier.',
    'Scaling filter': "Filtre d'agrandissement",
    'How the picture is enlarged to fit the screen.':
        "Comment l'image est agrandie pour remplir l'écran.",
    'Asynchronous shaders': 'Shaders asynchrones',
    'Fewer stutters when something new appears. It may be missing from the picture for a moment.':
        "Moins de saccades quand un élément nouveau apparaît. Il peut manquer un instant à l'image.",
    'Shader cache': 'Cache des shaders',
    'Keeps what was prepared for the next time, so that the game stutters less.':
        "Garde ce qui a été préparé pour la prochaine fois : le jeu saccade moins.",
    'Show frame rate': "Afficher le nombre d'images",
    'Shows the frames per second on the screen.': "Affiche les images par seconde à l'écran.",
    'Texture filtering': 'Filtrage des textures',
    'How textures are smoothed.': 'Comment les textures sont lissées.',
    'Sharpening': 'Netteté',
    'Stretch to the screen': "Étirer à l'écran",
    'Fills the whole screen, whatever its shape.': "Remplit tout l'écran, quelle que soit sa forme.",
    'Frame limit': "Limite d'images",
    'The most frames per second the game may show.':
        "Le nombre maximal d'images par seconde du jeu.",
    'Console mode': 'Mode de la console',
    'Docked looks better and needs a stronger graphics card.':
        'Sur le socle est plus beau et demande une carte graphique plus puissante.',
    'Fixes missing effects in some games. Slower.':
        'Corrige des effets absents dans certains jeux. Plus lent.',
    # PCSX2
    'Blending accuracy': 'Précision du mélange',
    'Higher fixes wrong shadows, lights and colours in some games, and is slower.':
        'Plus haute, elle corrige des ombres, lumières et couleurs dans certains jeux, mais est plus lente.',
    'Dithering': 'Tramage',
    'The fine dot pattern the PS2 uses to blend colours.':
        'Le fin motif de points que la PS2 utilise pour mêler les couleurs.',
    'Widescreen patches': 'Patchs écran large',
    'Shows more at the sides in the games that have a patch for it. Use it with the 16:9 aspect ratio.':
        "Montre plus sur les côtés dans les jeux qui ont un patch pour cela. À utiliser avec le format 16:9.",
    'No-interlacing patches': 'Patchs sans entrelacement',
    'Removes the shaking of some games that have a patch for it.':
        "Supprime le tremblement de certains jeux qui ont un patch pour cela.",
    'Deinterlacing': 'Désentrelacement',
    'Try another one if the picture shakes or shows lines.':
        "Essayez-en un autre si l'image tremble ou montre des lignes.",
    'Integer scaling': 'Agrandissement entier',
    'Enlarges by whole numbers only: sharper in some 2D games, with a border around.':
        "N'agrandit que par nombres entiers : plus net dans certains jeux 2D, avec une bordure.",
    'Makes the picture crisper (FidelityFX CAS).': "Rend l'image plus nette (FidelityFX CAS).",
    'TV effect': 'Effet télé',
    'Makes the picture look like an old television.': "Donne à l'image l'air d'une vieille télé.",
    'EE cycle rate': "Vitesse de l'EE",
    'Slows down or speeds up the emulated processor. Higher can smooth out games that dropped '
    'frames on the real console, and needs a faster computer.':
        "Ralentit ou accélère le processeur émulé. Plus haut peut rendre fluides les jeux qui "
        "ramaient sur la vraie console, et demande un ordinateur plus rapide.",
    'EE cycle skipping': "Saut de cycles de l'EE",
    'Helps a few games and makes most others worse.':
        'Aide quelques jeux et dégrade la plupart des autres.',
    'Multithreaded VU1': 'VU1 multithread',
    'Faster with four or more processor cores. A few games may hang with it.':
        "Plus rapide avec au moins quatre cœurs de processeur. Quelques jeux peuvent se figer.",
    # RPCS3
    'Shader mode': 'Mode des shaders',
    'Write color buffers': 'Écrire les tampons de couleur',
    'Fixes missing or wrong effects in some games. Slower.':
        'Corrige des effets absents ou faux dans certains jeux. Plus lent.',
    'Strict rendering': 'Rendu strict',
    'Draws exactly as the console does, without the higher internal resolution. Slower.':
        "Dessine exactement comme la console, sans la résolution interne plus haute. Plus lent.",
    'Multithreaded RSX': 'RSX multithread',
    'Faster with many processor cores.': 'Plus rapide avec beaucoup de cœurs de processeur.',
    'Relaxed ZCULL sync': 'Synchronisation ZCULL souple',
    'Faster in some games. May make lights and objects flicker.':
        'Plus rapide dans certains jeux. Lumières et objets peuvent clignoter.',
    'SPU block size': 'Taille des blocs SPU',
    'Mega and Giga can be faster. If the game crashes, go back to Safe.':
        'Mega et Giga peuvent être plus rapides. Si le jeu plante, revenez à Sûr.',
    # Cemu
    'Accurate GPU sync': 'Synchronisation précise du GPU',
    'Waits for the picture as the console does. Some games need it. Slower.':
        "Attend l'image comme la console. Certains jeux en ont besoin. Plus lent.",
    'Upscaling filter': "Filtre d'agrandissement",
    'How a picture smaller than the screen is enlarged.':
        "Comment une image plus petite que l'écran est agrandie.",
    'Downscaling filter': 'Filtre de réduction',
    'How a picture larger than the screen is made smaller.':
        "Comment une image plus grande que l'écran est réduite.",
    # Dolphin
    'Per-pixel lighting': 'Éclairage par pixel',
    'Smoother light. A few games look wrong with it.':
        "Lumière plus douce. Quelques jeux s'affichent mal avec.",
    'Custom textures': 'Textures personnalisées',
    "Uses the texture packs put in Dolphin's folder.":
        'Utilise les packs de textures placés dans le dossier de Dolphin.',
    'Widescreen hack': 'Astuce écran large',
    'Shows more at the sides in games made for 4:3. Things may appear or vanish at the edges.':
        "Montre plus sur les côtés dans les jeux faits pour le 4:3. Des éléments peuvent surgir "
        "ou disparaître sur les bords.",
    'Shader compilation': 'Compilation des shaders',
    'What to do when something new appears: wait for it, or draw it another way until it is ready.':
        "Que faire quand un élément nouveau apparaît : l'attendre, ou le dessiner autrement en attendant.",
    'Prepare shaders before starting': 'Préparer les shaders avant de commencer',
    'The game starts later and stutters less.': 'Le jeu démarre plus tard et saccade moins.',
    'Skip EFB access': "Ignorer les accès à l'EFB",
    'Faster. Some effects and pointers need it turned off.':
        "Plus rapide. Certains effets et pointeurs demandent de le désactiver.",
    'EFB copies to texture only': 'Copies EFB en texture seulement',
    'Faster. Turn it off if effects are missing.':
        'Plus rapide. Désactivez-le si des effets manquent.',
    'XFB copies to texture only': 'Copies XFB en texture seulement',
    'Faster. Turn it off if videos or screens are missing.':
        'Plus rapide. Désactivez-le si des vidéos ou des écrans manquent.',
    # shadPS4
    'Upscaling (FSR)': 'Agrandissement (FSR)',
    'Enlarges a small picture with more detail.': 'Agrandit une petite image avec plus de détails.',
    'Makes the picture crisper (FidelityFX RCAS).': "Rend l'image plus nette (FidelityFX RCAS).",
    'GPU readbacks': 'Relectures du GPU',
    'Linear image readbacks': 'Relectures des images linéaires',
    'Direct memory access': 'Accès direct à la mémoire',
    'Some games need it to draw everything. Slower.':
        'Certains jeux en ont besoin pour tout dessiner. Plus lent.',
    'For screens that can show it, in games that have it.':
        "Pour les écrans qui peuvent l'afficher, dans les jeux qui l'ont.",
    'PS4 Pro mode': 'Mode PS4 Pro',
    'Runs the game as on a PS4 Pro. Needs a stronger graphics card.':
        'Lance le jeu comme sur une PS4 Pro. Demande une carte graphique plus puissante.',
    # Vita3K
    'High accuracy': 'Haute précision',
    'Draws more precisely. Slower.': 'Dessine plus précisément. Plus lent.',
    'Disable surface sync': 'Désactiver la synchronisation des surfaces',
    'Faster. Turn it off if parts of the picture are missing.':
        "Plus rapide. Désactivez-le si des parties de l'image manquent.",
    'Screen filter': "Filtre d'écran",
    'PS TV mode': 'Mode PS TV',
    'Runs the game as on a PlayStation TV.': 'Lance le jeu comme sur une PlayStation TV.',
    # xemu
    'Picture size': "Taille de l'image",
    'How the picture fills the screen.': "Comment l'image remplit l'écran.",
    'Accurate sound': 'Son précis',
    "Adds the effects the console's sound chip made. Much slower.":
        'Ajoute les effets de la puce sonore de la console. Beaucoup plus lent.',
    '3D sound': 'Son 3D',
    'Places sounds around you with headphones.': 'Place les sons autour de vous avec un casque.',
    # Xenia
    'Accuracy': 'Précision',
    'Accurate fixes wrong colours and shadows in some games. Slower.':
        'Précise corrige des couleurs et des ombres dans certains jeux. Plus lent.',
}
