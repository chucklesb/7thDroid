{
  description = "7thDroid: development shell and the native mod loader (dinput.dll)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/1d060086d60cb76a40cf37109f979d88a5bd6396";

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};
      llvm = pkgs.llvmPackages_20;
      mingw = pkgs.pkgsCross.mingw32.windows.mingw_w64;
      # What `make dll` reads: nothing outside loader/. The DLL is not rebuilt when app code,
      # tests or assets change.
      dllSource = pkgs.lib.cleanSourceWith {
        src = ./.;
        filter = path: type:
          let rel = pkgs.lib.removePrefix (toString ./. + "/") (toString path);
          in (rel == "loader" || pkgs.lib.hasPrefix "loader/" rel)
             # See loaderSource: host binaries left by a `make` run must stay out.
             && rel != "loader/build" && !(pkgs.lib.hasPrefix "loader/build/" rel);
      };
      # The host tests also need lib/ (the .iro reader in lib/manager/iro.py), tests/ and assets/.
      loaderSource = pkgs.lib.cleanSourceWith {
        src = ./.;
        filter = path: type:
          let rel = pkgs.lib.removePrefix (toString ./. + "/") (toString path);
          in (rel == "loader" || pkgs.lib.hasPrefix "loader/" rel
              || rel == "lib" || pkgs.lib.hasPrefix "lib/" rel
              || rel == "assets" || pkgs.lib.hasPrefix "assets/" rel
              || rel == "tests" || pkgs.lib.hasPrefix "tests/" rel)
             # The FFNx bundle is prepared by packaging/fetch-ffnx.py; the loader build never uses it.
             && rel != "assets/ffnx" && !(pkgs.lib.hasPrefix "assets/ffnx/" rel)
             # A `make` run on this machine leaves host binaries in loader/build. A `path:` flake
             # copies ignored files too, and make would treat them as up to date in the sandbox.
             && rel != "loader/build" && !(pkgs.lib.hasPrefix "loader/build/" rel);
      };

      # The cross build: clang for 32-bit Windows (mingw-w64 import libraries, no C++ runtime).
      dllFlags = [
        "CLANGXX=${llvm.clang-unwrapped}/bin/clang++"
        "CLANG=${llvm.clang-unwrapped}/bin/clang"
        "RESOURCE_DIR=${llvm.clang}/resource-root"
        "LLD_LINK=${llvm.lld}/bin/lld-link"
        "MINGW=${mingw}"
        "MINGW_INC=${mingw.dev}/include"
      ];
    in
    {
      packages.${system} = {
        # loader/dinput.dll: one static 32-bit DLL; imports are Windows system DLLs only.
        dinput = pkgs.stdenvNoCC.mkDerivation {
          pname = "7thdroid-dinput";
          version = "0";
          src = dllSource;
          sourceRoot = "source/loader";
          nativeBuildInputs = [ pkgs.gnumake llvm.llvm ];
          dontConfigure = true;
          buildPhase = ''
            make dll OUT=build ${pkgs.lib.concatStringsSep " " dllFlags}
          '';
          installPhase = ''
            mkdir -p $out
            cp build/dinput.dll $out/
            ${llvm.llvm}/bin/llvm-objdump -p build/dinput.dll > $out/dinput.dll.objdump.txt
          '';
          # The shape the game needs: a real entry point, the system dinput forward, and no
          # import but KERNEL32 (the DLL carries no C runtime).
          doInstallCheck = true;
          installCheckPhase = ''
            dump=$out/dinput.dll.objdump.txt
            entry=$(sed -n 's/^AddressOfEntryPoint *//p' $dump)
            if [ -z "$entry" ] || [ "$entry" = 00000000 ]; then echo "no entry point" >&2; exit 1; fi
            grep -q 'DirectInputCreateA (forwarded to C:.Windows.System32.dinput.DirectInputCreateA)' $dump \
              || { echo "DirectInputCreateA is not forwarded to the system dinput.dll" >&2; exit 1; }
            others=$(sed -n 's/^ *DLL Name: //p' $dump | grep -vix 'KERNEL32.dll' || true)
            if [ -n "$others" ]; then echo "unexpected imports: $others" >&2; exit 1; fi
          '';
        };
        default = self.packages.${system}.dinput;
      };

      checks.${system} = {
        # Host tests of the portable core (sanitizers on), including the `.iro` reader against
        # lib/manager/iro.py.
        loader-core = pkgs.stdenv.mkDerivation {
          name = "7thdroid-loader-core-tests";
          src = loaderSource;
          sourceRoot = "source/loader";
          nativeBuildInputs = [ pkgs.gnumake pkgs.python3 ];
          dontConfigure = true;
          buildPhase = ''
            make test iro-check OUT=build TRACES=/nonexistent
          '';
          installPhase = "touch $out";
        };
        # The DLL builds and has the right shape.
        dinput = self.packages.${system}.dinput;
      };

      devShells.${system}.default = pkgs.mkShell {
        packages = [
          pkgs.gnumake
          # GTK 3 for Python and a virtual display, for the window tests (tests/test_ui_nav.py).
          (pkgs.python3.withPackages (ps: [ ps.pygobject3 ]))
          pkgs.gtk3
          pkgs.gobject-introspection
          pkgs.xvfb-run
          pkgs.gcc
          llvm.clang-unwrapped
          llvm.lld
          llvm.llvm
          pkgs.shellcheck
          # A full Bash: the stdenv's has no compgen, which lib/game_import.sh uses.
          pkgs.bashInteractive
          # What packaging/build-appimage.sh runs.
          pkgs.curl
          pkgs.squashfsTools
          pkgs.p7zip
          # What else the tests and the build call, so `nix develop --ignore-environment` has it all.
          pkgs.git
          pkgs.util-linux # flock
          pkgs.procps # ps, pgrep
          pkgs.nix # build-appimage.sh runs `nix build` for the loader
          pkgs.cacert
        ];
        GI_TYPELIB_PATH = pkgs.lib.makeSearchPath "lib/girepository-1.0" [
          pkgs.gtk3 pkgs.gobject-introspection pkgs.pango pkgs.gdk-pixbuf pkgs.atk pkgs.harfbuzz pkgs.glib
        ];
        LOADER_MINGW = "${mingw}";
        LOADER_MINGW_INC = "${mingw.dev}/include";
        LOADER_CLANGXX = "${llvm.clang-unwrapped}/bin/clang++";
        LOADER_RESOURCE_DIR = "${llvm.clang}/resource-root";
        LOADER_LLD_LINK = "${llvm.lld}/bin/lld-link";
        # Without the host's environment, curl has no certificates of its own to find.
        SSL_CERT_FILE = "${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt";
        shellHook = ''
          export XDG_DATA_DIRS="${pkgs.gsettings-desktop-schemas}/share/gsettings-schemas/${pkgs.gsettings-desktop-schemas.name}:${pkgs.gtk3}/share/gsettings-schemas/${pkgs.gtk3.name}:''${XDG_DATA_DIRS:-}"
          echo "loader: 'make -C loader test' (host tests), 'make -C loader dll' (dinput.dll; see the Makefile for variables)"
        '';
      };
    };
}
