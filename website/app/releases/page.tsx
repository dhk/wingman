import Link from "next/link";
import { marked } from "marked";
// The repo's release notes are the only copy; the page is rendered from them.
import source from "../../../docs/RELEASES.md?raw";

export const metadata = { title: "Wingman — release notes" };

const DOCS = "https://github.com/dhk/wingman/blob/main/docs/";
// Relative links resolve inside the repo's docs folder, not on this site.
const html = marked.parse(source.replace(/^# .*\n/, "").replace(/\]\((?!https?:|#|mailto:)/g, `](${DOCS}`), { async: false });

function Brand(){return <span className="brand"><i/>Wingman</span>}

export default function Releases(){return <>
  <header><div className="container nav"><Link href="/"><Brand/></Link><nav><Link href="/#manual">All guides</Link><Link href="/#start">Setup</Link></nav></div></header>
  <main className="container"><nav className="breadcrumb" aria-label="Breadcrumb"><ol><li><Link href="/">Wingman manual</Link></li><li aria-current="page">Release notes</li></ol></nav>
    <section className="nextIntro"><h1>Release notes</h1></section>
    <article className="releases" dangerouslySetInnerHTML={{__html:html}} />
    <footer><Brand/><p>Newest first</p><span className="footerLinks"><Link href="/">Manual ↑</Link><a href="https://www.dhk.io">DHK ↗</a></span></footer>
  </main>
  </>}
