{ lib
, stdenvNoCC
, python3
, qt6
, makeWrapper
, withGui ? true
}:

let
  pyEnv = if withGui
    then python3.withPackages (ps: [ ps.pyqt6 ])
    else python3;
in
stdenvNoCC.mkDerivation rec {
  pname = if withGui then "chameleon-installer" else "chameleon-tui";
  version = "0.9.14-BETA-20261231";

  src = ./.;

  nativeBuildInputs = [ makeWrapper ] ++ lib.optionals withGui [ qt6.wrapQtAppsHook ];
  buildInputs = [ pyEnv ] ++ lib.optionals withGui [ qt6.qtbase qt6.qtwayland ];

  dontBuild = true;
  dontWrapQtApps = true;

  installPhase = ''
    runHook preInstall

    mkdir -p $out/lib/chameleon-installer/chameleon \
             $out/lib/chameleon-installer/assets \
             $out/bin \
             $out/share/applications \
             $out/share/icons/hicolor/scalable/apps \
             $out/share/pixmaps \
             $out/share/polkit-1/actions \
             $out/share/polkit-1/rules.d

    install -m 0644 chameleon/*.py $out/lib/chameleon-installer/chameleon/
    install -m 0644 pwa-catalog.json $out/lib/chameleon-installer/pwa-catalog.json
    install -m 0644 repo-catalog.json $out/lib/chameleon-installer/repo-catalog.json
    install -m 0644 assets/chameleon-installer.svg $out/lib/chameleon-installer/assets/
    install -m 0755 bin/chameleon-pkg-helper $out/lib/chameleon-installer/chameleon-pkg-helper
    install -m 0755 bin/chameleon-askpass $out/bin/chameleon-askpass

    install -m 0755 bin/chameleon-tui $out/bin/chameleon-tui
    substituteInPlace $out/bin/chameleon-tui \
      --replace-fail "#!/usr/bin/env python3" "#!${pyEnv}/bin/python3"
    install -m 0755 bin/imos-chameleon $out/bin/imos-chameleon
    substituteInPlace $out/bin/imos-chameleon \
      --replace-fail "#!/usr/bin/env python3" "#!${pyEnv}/bin/python3"
    ln -sf $out/bin/imos-chameleon $out/bin/imos

    ${lib.optionalString withGui ''
      install -m 0755 bin/chameleon-installer $out/bin/chameleon-installer
      substituteInPlace $out/bin/chameleon-installer \
        --replace-fail "#!/usr/bin/env python3" "#!${pyEnv}/bin/python3"
      install -m 0755 bin/chameleon-tray $out/bin/chameleon-tray
      substituteInPlace $out/bin/chameleon-tray \
        --replace-fail "#!/usr/bin/env python3" "#!${pyEnv}/bin/python3"
      install -m 0644 assets/chameleon-installer.desktop $out/share/applications/
      install -m 0644 assets/chameleon-updater.desktop $out/share/applications/
      install -m 0644 assets/chameleon-tray.desktop $out/share/applications/
      install -m 0644 assets/chameleon-installer.svg $out/share/icons/hicolor/scalable/apps/
      install -m 0644 assets/chameleon-installer.svg $out/share/pixmaps/
      install -m 0644 assets/org.imagineos.chameleon.policy $out/share/polkit-1/actions/
      install -m 0644 assets/49-imagineos-chameleon.rules $out/share/polkit-1/rules.d/
    ''}

    runHook postInstall
  '';

  postFixup = ''
    wrapProgram $out/bin/chameleon-tui \
      --prefix PYTHONPATH : "$out/lib/chameleon-installer"
    wrapProgram $out/bin/imos-chameleon \
      --prefix PYTHONPATH : "$out/lib/chameleon-installer"
    ${lib.optionalString withGui ''
      wrapQtApp $out/bin/chameleon-installer \
        --prefix PYTHONPATH : "$out/lib/chameleon-installer"
      wrapQtApp $out/bin/chameleon-tray \
        --prefix PYTHONPATH : "$out/lib/chameleon-installer"
    ''}
  '';

  meta = with lib; {
    description = "Chameleon Installer & TUI — Unified Cross-Distro App Store & System Updater (NixOS, Flatpak, AppImage & Native Repos)";
    homepage = "https://imagineos.net/";
    license = licenses.gpl3Plus;
    platforms = platforms.linux;
    mainProgram = if withGui then "chameleon-installer" else "chameleon-tui";
  };
}
