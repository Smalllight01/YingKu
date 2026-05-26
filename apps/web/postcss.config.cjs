module.exports = {
  plugins: {
    tailwindcss: {},
    'postcss-preset-env': {
      features: {
        'color-functional-notation': true,
        'color-mix': false,
        'nesting-rules': false,
        'custom-properties': false,
        'custom-media-queries': false,
        'media-query-ranges': false,
        'not-pseudo-class': false,
        'is-pseudo-class': false,
        'has-pseudo-class': false,
        'focus-visible-pseudo-class': false
      },
      stage: 1
    },
    autoprefixer: {}
  }
}
