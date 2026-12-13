import ChannelPlanCard from "./ChannelPlan";
import PlanTableCard from "./PlanTable";
import { Hint } from "@/components/ui/primitives";

export default function Tariffs() {
  return (
    <div className="min-w-0 space-y-5">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold">Тарифы</h1>
        <Hint>
          Каждый вид тарифа в своей колонке: цена, доставка, что даёт ИИ, сколько может стоить месяц и сколько
          остаётся. Id и уровень тарифа здесь не меняются.
        </Hint>
      </div>
      <PlanTableCard />
      <ChannelPlanCard />
    </div>
  );
}
