import { HouseHome } from "../../components/House/HouseHome";
import { Landing } from "../../components/Landing/Landing";
import { Navbar } from "../../components/Navbar/Navbar";
import { isTenantSubdomainHost } from "../../utils/tenantSubdomain";
import "./page.css";

export default function Root() {
  if (isTenantSubdomainHost()) {
    return (
      <main className="root-page">
        <Navbar />
        <Landing />
      </main>
    );
  }

  return <HouseHome />;
}
