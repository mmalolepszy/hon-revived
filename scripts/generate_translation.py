#!/usr/bin/env python

import asyncio
import json
import re
import sys
from pathlib import Path

from pyhon import HonAPI

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent.parent))

from scripts.translation_keys import SENSOR, SELECT, PROGRAMS, NAMES, CLIMATE
from custom_components.hon import const


async def check_translation_files(translations):
    for language in const.LANGUAGES:
        path = translations / f"{language}.json"
        if not path.is_file():
            async with HonAPI(anonymous=True) as hon:
                keys = await hon.translation_keys(language)
                save_json(path, keys)


def load_hon_translations():
    translations = Path(__file__).parent / "translations"
    translations.mkdir(exist_ok=True)
    asyncio.run(check_translation_files(translations))
    return {f.stem: f for f in translations.glob("*.json")}


def load_hass_translations():
    translations = (
        Path(__file__).parent.parent / "custom_components" / "hon" / "translations"
    )
    return {f.stem: f for f in translations.glob("*.json")}


def load_json(path):
    if path:
        with open(path, "r") as file:
            return json.loads(file.read())
    return {}


def save_json(path, keys):
    with open(path, "w") as json_file:
        json_file.write(json.dumps(keys, indent=4, ensure_ascii=False))


def load_key(full_key, json_data):
    """Text of the key in this language, or None (Home Assistant falls back to English)."""
    if isinstance(full_key, list):
        parts = [load_key(item, json_data) for item in full_key]
        return None if None in parts else " ".join(part.strip() for part in parts)
    result = json_data
    for key in full_key.split("."):
        result = result.get(key, {}) if isinstance(result, dict) else {}
    # Only text is a name: some dictionaries map a key to a group of keys
    return result if isinstance(result, str) and result else None


def load_keys(full_key, json_data):
    blacklist = ["description", "desctiption", "_recipe_", "_guided_"]
    first, last = full_key.split(".")
    data = json_data.get(first, {}).get(last, {})
    return {
        key.strip().lower(): value
        for key, value in data.items()
        # Only text is a name: some programs map to a group of recipes
        if isinstance(value, str)
        and not any(b in key.lower() for b in blacklist)
        and re.findall("^[a-z0-9-_]+$", key.strip().lower())
    }


def add_data(old, original, data, name, entity="sensor"):
    sensor = old.setdefault("entity", {}).setdefault(entity, {})
    for number, phase in data.items():
        state = sensor.setdefault(name, {}).setdefault("state", {})
        if key := load_key(phase, original):
            state[str(number)] = key


def set_text(data, key, text):
    if text is not None:
        data[key] = text


def prune(data):
    """Remove the groups left empty by skipped names."""
    for key in [k for k, v in data.items() if isinstance(v, dict)]:
        if not prune(data[key]):
            del data[key]
    return data


def strip_keys(data):
    """Remove whitespace around keys, like the newline in older "LIGHT_FAN\\n"."""
    if not isinstance(data, dict):
        return data
    result = {}
    for key, value in data.items():
        result.setdefault(key.strip(), strip_keys(value))
    return result


def add_missing(existing, generated):
    """Add the generated names missing from existing, keeping the existing ones."""
    for key, value in generated.items():
        if key not in existing:
            existing[key] = value
        elif isinstance(existing[key], dict) and isinstance(value, dict):
            add_missing(existing[key], value)
    return existing


def translate_login(old, original):
    login = old.setdefault("config", {}).setdefault("step", {}).setdefault("user", {})
    description = load_key("CUBE90_ALEXA.HAIER_SMART_SKILLS.STEP_2", original)
    set_text(login, "description", description)
    data = login.setdefault("data", {})
    set_text(data, "email", load_key("PET.EDIT_PET_PROFESSIONALS.EMAIL", original))
    set_text(data, "password", load_key("CUBE90_GLOBAL.GENERAL.PASSWORD", original))


def main():
    hass = load_hass_translations()
    hon = load_hon_translations()
    base_path = Path(__file__).parent.parent / "custom_components/hon/translations"
    for language in const.LANGUAGES:
        original = load_json(hon.get(language, ""))
        existing = strip_keys(load_json(hass.get(language, "")))
        generated = {}
        for name, data in SENSOR.items():
            add_data(generated, original, data, name)
        for name, data in SELECT.items():
            add_data(generated, original, data, name, "select")
        for entity, data in PROGRAMS.items():
            for name, program in data.items():
                select = generated.setdefault("entity", {}).setdefault(entity, {})
                select.setdefault(name, {})["state"] = load_keys(program, original)
        for entity, data in NAMES.items():
            for name, key in data.items():
                select = generated.setdefault("entity", {}).setdefault(entity, {})
                set_text(select.setdefault(name, {}), "name", load_key(key, original))
        for name, modes in CLIMATE.items():
            climate = generated.setdefault("entity", {}).setdefault("climate", {})
            attr = climate.setdefault(name, {}).setdefault("state_attributes", {})
            for mode, data in modes.items():
                mode_name = load_key(data["name"], original)
                set_text(attr.setdefault(mode, {}), "name", mode_name)
                if isinstance(data["state"], dict):
                    for state, key in data["state"].items():
                        mode_state = load_key(key, original)
                        set_text(attr[mode].setdefault("state", {}), state, mode_state)
                else:
                    attr[mode]["state"] = load_keys(data["state"], original)

        translate_login(generated, original)
        # Existing names are not reworded: delete an entry to regenerate it
        translations = add_missing(existing, prune(generated))
        save_json(base_path / f"{language}.json", translations)


if __name__ == "__main__":
    main()
