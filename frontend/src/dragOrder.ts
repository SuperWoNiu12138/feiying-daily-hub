import {ref} from 'vue'

// Reorder a list by dragging a row's handle. Only a press on the handle makes its row draggable, so the rest of the
// row keeps normal text selection and clicks.
export function useDragOrder(move:(from:number,to:number)=>void){
  const dragging=ref<number|null>(null)
  const over=ref<number|null>(null)
  const grabbed=ref<number|null>(null)
  const end=()=>{dragging.value=over.value=grabbed.value=null}
  const drop=(index:number)=>{
    if(dragging.value!==null)move(dragging.value,index)
    end()
  }
  return {dragging,over,grabbed,end,drop}
}
