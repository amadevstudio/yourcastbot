import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { useMe } from "./session";

const ASK_AGAIN = 5000;
const TIMES = 6;

/** What the person follows. While the server reads some shows' newest episodes it is asked again, a few times. */
export function useLibrary() {
  const { data: me } = useMe();
  return useQuery({
    queryKey: ["library"],
    queryFn: api.library,
    enabled: me?.signed_in === true,
    refetchInterval: ({ state }) => (state.data?.refreshing && state.dataUpdateCount < TIMES ? ASK_AGAIN : false),
  });
}
