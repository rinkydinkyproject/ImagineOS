{
  description = "Chameleon Installer & Chameleon-TUI — Cross-Distro Unified Linux App Store & System Updater (ImagineOS Project)";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = nixpkgs.lib.genAttrs systems;
    in {
      packages = forAllSystems (system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in {
          chameleon-installer = pkgs.callPackage ./default.nix { withGui = true; };
          chameleon-tui = pkgs.callPackage ./default.nix { withGui = false; };
          default = pkgs.callPackage ./default.nix { withGui = true; };
        }
      );

      apps = forAllSystems (system: {
        default = {
          type = "app";
          program = "${self.packages.${system}.chameleon-installer}/bin/chameleon-installer";
        };
        chameleon-installer = {
          type = "app";
          program = "${self.packages.${system}.chameleon-installer}/bin/chameleon-installer";
        };
        chameleon-tui = {
          type = "app";
          program = "${self.packages.${system}.chameleon-tui}/bin/chameleon-tui";
        };
      });

      nixosModules.default = { pkgs, ... }: {
        environment.systemPackages = [
          self.packages.${pkgs.system}.chameleon-installer
        ];
        security.polkit.enable = true;
      };
    };
}
