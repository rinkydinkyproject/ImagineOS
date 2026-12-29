{
  description = "KuvaHaus — Clean-Room Unified RAW, Film, Geometry & Creative Photography Suite";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs systems;
    in
    {
      packages = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = pkgs.stdenv.mkDerivation {
            pname = "kuvahaus";
            version = "0.4.${self.lastModifiedDate or "dev"}";
            src = ./.;

            nativeBuildInputs = [
              pkgs.cmake
              pkgs.ninja
              pkgs.pkg-config
              pkgs.qt6.wrapQtAppsHook
            ];

            buildInputs = [
              pkgs.qt6.qtbase
              pkgs.qt6.qtdeclarative
              pkgs.qt6.qtsvg
              pkgs.qt6.qtwebengine
              pkgs.libraw
              pkgs.lensfun
              pkgs.exiv2
              pkgs.lcms2
              pkgs.fftwFloat
              pkgs.libtiff
              pkgs.libpng
              pkgs.libjpeg
              pkgs.libwebp
              pkgs.libjxl
              pkgs.libheif
              pkgs.libavif
              pkgs.sqlite
            ];

            cmakeFlags = [
              "-DCMAKE_BUILD_TYPE=Release"
              "-DPH_BUILD_TESTS=OFF"
            ];

            meta = with pkgs.lib; {
              description = "Unified clean-room RAW, film emulation, geometry, and creative FX suite";
              homepage = "https://kuvahaus.org";
              license = licenses.gpl3Plus;
              platforms = platforms.linux;
              mainProgram = "kuvahaus";
            };
          };
          kuvahaus = self.packages.${system}.default;
        });

      apps = forAllSystems (system: {
        default = {
          type = "app";
          program = "${self.packages.${system}.default}/bin/kuvahaus";
        };
        cli = {
          type = "app";
          program = "${self.packages.${system}.default}/bin/kuvahaus-cli";
        };
      });

      devShells = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          default = pkgs.mkShell {
            inputsFrom = [ self.packages.${system}.default ];
            packages = [ pkgs.clang-tools pkgs.gdb ];
          };
        });

      nixosModules.default = { pkgs, ... }: {
        environment.systemPackages = [
          self.packages.${pkgs.stdenv.hostPlatform.system}.default
        ];
      };
    };
}
