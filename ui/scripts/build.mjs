import { build } from 'vite'
import ts from 'typescript'

// Piped child processes are unavailable in the review sandbox. TypeScript is
// already installed; transpile in-process and let Vite/Rollup bundle the result.
await build({
  configFile: false,
  esbuild: false,
  resolve: { preserveSymlinks: true },
  plugins: [{
    name: 'typescript-in-process',
    enforce: 'pre',
    transform(source, id) {
      if (!/\.[jt]sx?$/.test(id)) return null
      source = source.replaceAll('process.env.NODE_ENV', '"production"')
      if (id.includes('node_modules')) return source
      return ts.transpileModule(source, {
        fileName: id,
        compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, jsx: ts.JsxEmit.ReactJSX },
      }).outputText
    },
  }],
  build: { target: 'esnext', minify: false, cssMinify: false },
})
