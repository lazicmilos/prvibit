import Link from "next/link";

export default function NotFound() {
  return (
    <div className="space-y-4">
      <h1>Stranica ne postoji</h1>
      <p>
        Možda je link zastareo. Pogledaj <Link href="/modeli/">listu modela</Link>.
      </p>
    </div>
  );
}
