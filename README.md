# cs.blend

Blender add-on suite by ed3n: all cs. add-ons (cs.sticker, cs.charm,
cs.weapon, cs.agent, cs.map, cs.chicken) in one install. Needs Blender 5.2
or newer. cs.anim (CS2 animations and more) is coming soon.

More: [ed3n.gallery/apps/cs-blend](https://ed3n.gallery/apps/cs-blend/)

## Install

1. Download [cs_blend.zip](https://github.com/ed3ntim/cs.blend/releases/latest/download/cs_blend.zip).
2. Blender: *Edit > Preferences > Get Extensions > Install from Disk*, pick the zip.
3. Switch off single cs. add-ons you have installed, the suite brings them along.

No game files are included: the libraries come from your own Counter-Strike 2
installation, see [Libraries](#libraries).

## Use

- 3D Viewport sidebar (`N`), tab **cs.blend**: the buttons on top pick the
  module, below are its panels.
- *Preferences > Add-ons > cs.blend*: one switch per module and, under the
  arrow, the module's own settings. A module is skipped (with a note) when
  the same add-on is enabled on its own, or when Blender is too old for it.

## Updates

The download includes the modules so you can work offline. On the first
startup with *Allow Online Access* enabled (*Preferences > System*), a new
profile automatically installs newer or missing enabled modules from their
public GitHub releases. Restart Blender when prompted to load the new code.
If a download fails, cs.blend retries that module on the next online startup.

Profiles with a previous update check keep their existing workflow.
After setup, cs.blend checks daily and asks before installing updates.
Use *Check for Update* in the preferences to check manually. A module
can update independently of the suite. Restart Blender after installation.
Settings and libraries are kept. An add-on that does not load after an
update is skipped with a note, the others keep running. The next check
offers to install it again.

## Libraries

Every module creates its library from your own CS2 installation:
*Preferences > Add-ons > cs.blend*, open the module, *Create Library*. They
go to `cs-library` in your user folder unless you set another folder.

## Development

The modules are copies of the single add-ons, never edited here:

```
python tools/sync_modules.py                    # every module at HEAD of ../cs.<name>
python tools/sync_modules.py cs_sticker=v2.1.0  # one module at a tag
python tools/sync_modules.py --check            # vendored copies == modules.lock.toml?
python tools/build_zip.py                       # dist/cs_blend-<version>.zip
blender -b --factory-startup --python tests/run_tests.py
```

No system Python needed: Blender's own `python.exe` runs the tools.

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md), Copyright 2026 ed3n.
Free for noncommercial use. Any commercial use needs a written agreement,
see [COMMERCIAL.md](COMMERCIAL.md). Contact: contact@ed3n.gallery
