uniform sampler2D frosted;
uniform sampler2D sharp;
uniform sampler2D foreground;
uniform vec2 paneSize;
uniform vec4 sampleBox;
uniform vec4 optics; // radius, bevel width, displacement, dispersion
uniform vec4 tint;
uniform vec3 layers; // sharp share, foreground present, dark theme
varying vec2 uv;

vec2 sampleAt(vec2 p) {
    return clamp((p + sampleBox.xy) / sampleBox.zw, 0.0, 1.0);
}

vec3 backdrop(vec2 p) {
    vec2 at = sampleAt(p);
    vec3 color = texture2D(frosted, at).rgb;
    if (layers.x > 0.0)
        color = mix(color, texture2D(sharp, at).rgb, layers.x);
    return color;
}

void main() {
    vec2 p = uv * paneSize;
    vec2 centered = p - paneSize * 0.5;
    vec2 q = abs(centered) - (paneSize * 0.5 - optics.x);
    vec2 corner = max(q, 0.0);
    float lengthToCorner = length(corner);
    float inset = optics.x - lengthToCorner - min(max(q.x, q.y), 0.0);
    vec2 normal = lengthToCorner > 0.001 ? corner / lengthToCorner
                  : (q.x > q.y ? vec2(1.0, 0.0) : vec2(0.0, 1.0));
    normal *= sign(centered);
    float bevel = 1.0 - smoothstep(0.0, optics.y, inset);
    vec2 bent = p + normal * optics.z * bevel;
    vec3 color = backdrop(bent);
    if (optics.w > 0.0 && bevel > 0.0) {
        vec2 split = normal * optics.w * bevel * bevel;
        color.r = mix(color.r, backdrop(bent + split).r, 0.65);
        color.b = mix(color.b, backdrop(bent - split).b, 0.65);
    }
    color = mix(color, tint.rgb, tint.a);
    float light = 1.0 - smoothstep(0.6, 2.6, inset);
    float top = 0.3 + 0.7 * max(0.0, -normal.y);
    color = mix(color, vec3(1.0), light * top * mix(0.72, 0.27, layers.z));
    float line = 1.0 - smoothstep(0.35, 1.05, inset);
    color *= 1.0 - line * mix(0.19, 0.34, layers.z) * (1.0 - top * 0.8);
    if (layers.y > 0.0) {
        // The glyph layer has independent optics, confined to the bevel.
        vec2 glyphUV = (p + normal * min(optics.z * 0.28, 1.6) * bevel) / paneSize;
        vec4 glyph = texture2D(foreground, clamp(glyphUV, 0.0, 1.0));
        color = mix(color, glyph.rgb, glyph.a);
    }
    gl_FragColor = vec4(color, 1.0);
}
