import re

def replace_placeholders_recursive(text, name_to_term):
    """Expand presets; leave unknown or cyclic references literal."""
    pattern = re.compile(r"\{([^}]+)\}")
    def expand(value, stack):
        def substitute(match):
            name = match.group(1).strip()
            if name not in name_to_term or name in stack or len(stack) >= 32:
                return match.group(0)
            result = "(" + expand(str(name_to_term[name]), stack + (name,)) + ")"
            if len(result) > 100000:
                return match.group(0)
            return result
        return pattern.sub(substitute, value)
    return expand(text, ())
